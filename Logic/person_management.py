"""Authorized person workflows. Controllers must supply server-side session IDs."""
from contextlib import contextmanager
from datetime import date
from Logic.authorization import require_transaction_permission, require_person_owner
from Logic.logic_utils import logic_transaction, ValidationError, AuthorizationError, NotFoundError, ConflictError
from Model.user_model import User, user_cursor
from Model.role_model import Role
from Model.attendee_model import Attendee
from Model.volunteer_model import Volunteer
from Model.donor_model import Donor
from Model.restriction_model import PersonRestriction
from Model.audit_model import AuditLog, AuditAction, AuditEntity

_MODELS = {'Attendee': Attendee, 'Volunteer': Volunteer, 'Donor': Donor}
_TABLES = {'Attendee': 'attendees', 'Volunteer': 'volunteers', 'Donor': 'donors'}

def _kind(kind):
    if not isinstance(kind, str) or kind not in _MODELS:
        raise ValidationError('Invalid person type.')
    return kind

def _id(value):
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise ValidationError('Invalid record identifier.')
    return value

def _text(value, maximum, required=False):
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ValidationError('Expected text.')
    value = value.strip()
    if len(value) > maximum or (required and not value) or '\x00' in value:
        raise ValidationError('Invalid text length or content.')
    try:
        if len(value.encode('utf-8')) > 65535:
            raise ValidationError('Text exceeds storage capacity.')
    except UnicodeError as exc:
        raise ValidationError('Invalid text encoding.') from exc
    return value or None

def _number(value, optional=False):
    if optional and value is None:
        return None
    if type(value) is not int or not 0 <= value <= 2147483647:
        raise ValidationError('Expected a nonnegative integer.')
    return value

def _choice(value, choices):
    if value not in choices:
        raise ValidationError('Invalid selection.')
    return value

@contextmanager
def _authorized(uid, version, permission, admin=False, targets=()):
    with logic_transaction() as conn:
        try:
            require_transaction_permission(uid, version, permission, conn,
                                           admin_required=admin, target_user_ids=targets)
            yield conn
        except PermissionError as exc:
            raise AuthorizationError('Access denied.') from exc
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

def _lock(kind, pid, conn):
    with user_cursor(connection=conn) as cursor:
        cursor.execute(f'SELECT id FROM {_TABLES[kind]} WHERE id = %s FOR UPDATE', (_id(pid),))
        if cursor.fetchone() is None:
            raise NotFoundError('Person record not found.')
    record = _MODELS[kind].get_by_id(pid, connection=conn)
    if record is None:
        raise NotFoundError('Person record not found.')
    return record

def _owner(kind, record):
    return record['userId'] if kind == 'Attendee' else record.user_id

def _audit(uid, kind, pid, conn, action, owner=None, old=None, new=None):
    AuditLog.record(action=action, entity_type=kind, entity_id=pid,
                    performed_by=uid, target_user_id=owner, connection=conn,
                    old_values=old, new_values=new)

def get_my_person_records(user_id, session_version, person_type):
    kind = _kind(person_type)
    with _authorized(user_id, session_version, _TABLES[kind]+'.view_own') as conn:
        return _MODELS[kind].get_by_user_id(user_id, connection=conn)

def get_my_person_record(user_id, session_version, person_type, person_id):
    kind = _kind(person_type)
    with _authorized(user_id, session_version, _TABLES[kind]+'.view_own') as conn:
        return require_person_owner(user_id, session_version, kind, _id(person_id), connection=conn)

def get_person_records(user_id, session_version, person_type, search='', status=None, sort='newest'):
    kind = _kind(person_type)
    with _authorized(user_id, session_version, _TABLES[kind]+'.view_all', kind=='Volunteer') as conn:
        search = _text(search, 255) or ''
        if kind == 'Attendee':
            _choice(status, (None, 'All', 'Staff Entry', 'Survey'))
            _choice(sort, ('newest','oldest','name','age'))
            return Attendee.get_all(entry_type=status, search=search, sort=sort, connection=conn)
        _choice(status, (None,'All','active','inactive','pending') if kind=='Volunteer' else (None,'All','active','lapsed'))
        return _MODELS[kind].get_all(status=None if status=='All' else status, search=search, connection=conn)

def get_person_record(user_id, session_version, person_type, person_id):
    kind = _kind(person_type)
    with _authorized(user_id, session_version, _TABLES[kind]+'.view_all', kind=='Volunteer') as conn:
        return _lock(kind, person_id, conn)

def _fields(kind, fields):
    limits = {'email':255,'phone':20,'gender':20,'event_preferences':65535,'resources_donated':65535}
    allowed = {'email','phone','preferred_contact'}
    allowed |= {'personal_identifier','age','gender','name','volunteer_interest','first_shared_at'} if kind=='Attendee' else ({'fullname','age','gender','event_preferences','hours_contributed','events_participated','status'} if kind=='Volunteer' else {'name','grant_awarded','resources_donated','status'})
    if set(fields)-allowed:
        raise ValidationError('Unsupported person fields.')
    result = {}
    for key, value in fields.items():
        if key in limits:
            result[key] = _text(value, limits[key])
        elif key in ('personal_identifier','fullname','name'):
            result[key] = _text(value,150,not (kind=='Attendee' and key=='name'))
        elif key == 'volunteer_interest':
            if type(value) is not bool:
                raise ValidationError('Volunteer interest must be a boolean.')
            result[key] = value
        elif key == 'first_shared_at':
            if isinstance(value, str):
                try:
                    parsed = date.fromisoformat(value)
                except ValueError as exc:
                    raise ValidationError('Invalid first-shared date.') from exc
                if parsed.isoformat() != value:
                    raise ValidationError('Expected YYYY-MM-DD.')
                value = parsed
            if value is not None and (type(value) is not date or value.year < 1000):
                raise ValidationError('Invalid first-shared date.')
            result[key] = value
        elif key == 'preferred_contact':
            result[key] = _choice(value, ('email','phone'))
        elif key == 'status':
            result[key] = _choice(value, ('active','inactive','pending') if kind=='Volunteer' else ('active','lapsed'))
        else:
            result[key] = _number(value, key=='age')
            if kind=='Attendee' and key=='age' and value == 0:
                raise ValidationError('Age must be positive.')
    return result

def create_person(user_id, session_version, person_type, **fields):
    kind = _kind(person_type)
    with _authorized(user_id, session_version, _TABLES[kind]+'.create', kind!='Attendee') as conn:
        values = _fields(kind, fields)
        required = {'preferred_contact', {'Attendee':'personal_identifier','Volunteer':'fullname','Donor':'name'}[kind]}
        if not required.issubset(values):
            raise ValidationError('Required person fields are missing.')
        if kind=='Attendee':
            values['entry_type']='Staff Entry'
        record = _MODELS[kind](**values)
        record.save(connection=conn)
        _audit(user_id,kind,record.id,conn,AuditAction.RECORD_CREATED,new={'changed_fields':sorted(values)})
        return record.id

def update_person(user_id, session_version, person_type, person_id, **fields):
    kind = _kind(person_type)
    with _authorized(user_id,session_version,_TABLES[kind]+'.edit',True) as conn:
        # Use current locking read for the full row, not an earlier snapshot.
        with user_cursor(connection=conn,dictionary=True) as cursor:
            cursor.execute(f'SELECT * FROM {_TABLES[kind]} WHERE id = %s FOR UPDATE',(_id(person_id),))
            row=cursor.fetchone()
        if row is None:
            raise NotFoundError('Person record not found.')
        if kind=='Donor':
            row['name']=row.pop('fullname')
        record=_MODELS[kind](**row)
        values=_fields(kind,fields)
        changed=[key for key,value in values.items() if getattr(record,key)!=value]
        if not changed:
            return False
        for key in changed:
            setattr(record,key,values[key])
        if kind=='Attendee':
            record.update(connection=conn)
        else:
            record.save(connection=conn)
        _audit(user_id,kind,person_id,conn,AuditAction.RECORD_UPDATED,record.user_id,new={'changed_fields':sorted(changed)})
        return True

def get_attendee_stats(user_id, session_version):
    with _authorized(user_id, session_version, 'attendees.view_all') as conn:
        return Attendee.get_stats(connection=conn)

def get_donor_donations(user_id, session_version, donor_id, own=True):
    if type(own) is not bool:
        raise ValidationError('Invalid access scope.')
    with _authorized(user_id,session_version,'donors.view_own' if own else 'donors.view_all') as conn:
        if own:
            require_person_owner(user_id,session_version,'Donor',_id(donor_id),connection=conn)
        else:
            _lock('Donor',donor_id,conn)
        return Donor.get_donations(donor_id,connection=conn)

def record_donation(user_id,session_version,donor_id,donation_date,donation_type,amount,description=None):
    with _authorized(user_id,session_version,'donors.edit',True) as conn:
        record=_lock('Donor',donor_id,conn)
        if PersonRestriction.is_person_restricted('Donor',donor_id,connection=conn):
            raise AuthorizationError('This participation is currently restricted.')
        if isinstance(donation_date,str):
            donation_date=date.fromisoformat(donation_date)
        if type(donation_date) is not date or donation_date.year<1000:
            raise ValidationError('Invalid donation date.')
        donation_id=Donor.add_donation(donor_id,donation_date,donation_type,Donor.validate_amount(amount),_text(description,255),connection=conn)
        _audit(user_id,'Donation',donation_id,conn,AuditAction.RECORD_CREATED,record.user_id,new={'donor_id':donor_id})
        return donation_id

def set_person_account_link(user_id,session_version,person_type,person_id,target_user_id,linked):
    kind=_kind(person_type)
    _id(target_user_id)
    if type(linked) is not bool:
        raise ValidationError('Invalid link operation.')
    with _authorized(user_id,session_version,'users.manage',True,(target_user_id,)) as conn:
        record=_lock(kind,person_id,conn)
        owner=_owner(kind,record)
        if linked:
            if owner==target_user_id:
                return False
            if owner is not None:
                raise ConflictError('Person already linked.')
            target=User.get_by_id(target_user_id,connection=conn)
            if not Role.has_role(target_user_id,kind,connection=conn):
                raise AuthorizationError('Matching account role required.')
            if not _MODELS[kind].link_user(person_id,target_user_id,connection=conn):
                raise ConflictError('Account link failed.')
        else:
            if owner!=target_user_id:
                raise ConflictError('Account link does not match.')
            # Scheduled restrictions must not be bypassed either.
            restrictions=PersonRestriction.get_target_restrictions(kind,person_id,connection=conn)
            if any(r['restriction_status'] in ('Active','Scheduled') for r in restrictions):
                raise ConflictError('Resolve active or scheduled restrictions before unlinking.')
            if not _MODELS[kind].unlink_user(person_id,target_user_id,connection=conn):
                raise ConflictError('Account unlink failed.')
        action=getattr(AuditAction,kind.upper()+'_ACCOUNT_'+('LINKED' if linked else 'UNLINKED'))
        _audit(user_id,kind,person_id,conn,action,target_user_id,{'user_id':owner},{'user_id':target_user_id if linked else None})
        return True

def get_restrictions(user_id,session_version,**filters):
    with _authorized(user_id,session_version,'users.restrict',True) as conn:
        if set(filters)-{'target_type','target_id','restriction_type','restriction_status','limit','offset'}:
            raise ValidationError('Unsupported restriction filters.')
        return PersonRestriction.get_all(connection=conn,**filters)

def create_restriction(user_id,session_version,target_type,target_id,restriction_type,reason,notes=None,start_date=None,expiration_date=None):
    _id(target_id)
    with _authorized(user_id,session_version,'users.restrict',True) as conn:
        record=PersonRestriction.create(target_type,target_id,restriction_type,reason,user_id,conn,notes=notes,start_date=start_date,expiration_date=expiration_date)
        _audit(user_id,AuditEntity.PERSON_RESTRICTION,record.id,conn,AuditAction.RESTRICTION_CREATED,target_id if target_type=='User' else None,new={'target_type':target_type,'target_id':target_id,'restriction_type':restriction_type,'start_date':record.start_date,'expiration_date':record.expiration_date})
        return record.id

def revoke_restriction(user_id,session_version,restriction_id):
    with _authorized(user_id,session_version,'users.restrict',True) as conn:
        record=PersonRestriction.get_by_id(_id(restriction_id),connection=conn)
        if record is None:
            raise NotFoundError('Restriction not found.')
        if not PersonRestriction.revoke(restriction_id,user_id,conn):
            return False
        _audit(user_id,AuditEntity.PERSON_RESTRICTION,restriction_id,conn,AuditAction.RESTRICTION_REVOKED,record['user_id'],new={'restriction_status':'Revoked'})
        return True
