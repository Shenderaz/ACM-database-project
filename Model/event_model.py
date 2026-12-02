from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal
from Model.user_model import user_cursor


@dataclass
class Event:
    type_id: int
    location: str
    event_date: date
    id: int | None = None
    status: str = 'upcoming'
    attendance: int | None = None
    volunteers: int = 0
    event_budget: Decimal = Decimal('0.00')
    volunteers_needed: int = 0
    volunteer_hours: int = 0
    impact: str | None = None
    money_donated: Decimal = Decimal('0.00')
    current_budget: Decimal = Decimal('0.00')
    current_costs: Decimal = Decimal('0.00')
    total_donation_count: int = 0
    dietary_restrictions: str | None = None
    food_preferences: str | None = None

    @staticmethod
    def _validate_id(value, field_name):
        if type(value) is not int or not 1 <= value <= 2147483647:
            raise ValueError(f'Invalid {field_name}')

    def _validate(self):
        self._validate_id(self.type_id, 'event type ID')
        if not isinstance(self.location, str) or not self.location.strip() or len(self.location) > 120:
            raise ValueError('Invalid event location')
        if type(self.event_date) is not date or self.event_date.year < 1000:
            raise ValueError('Invalid event date')
        if self.status not in ('upcoming', 'active', 'completed', 'cancelled'):
            raise ValueError('Invalid event status')
        for name in ('attendance','volunteers','volunteers_needed','volunteer_hours','total_donation_count'):
            value = getattr(self, name)
            if name == 'attendance' and value is None:
                continue
            if type(value) is not int or not 0 <= value <= 2147483647:
                raise ValueError(f'Invalid {name}')
        for name in ('event_budget','money_donated','current_budget','current_costs'):
            value = getattr(self, name)
            if type(value) not in (int, Decimal):
                raise ValueError(f'Invalid {name}')
            amount = Decimal(value)
            if not amount.is_finite() or not 0 <= amount <= Decimal('99999999.99') or amount != amount.quantize(Decimal('0.01')):
                raise ValueError(f'Invalid {name}')
        for name in ('impact','dietary_restrictions','food_preferences'):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or len(value.encode('utf-8')) > 65535):
                raise ValueError(f'Invalid {name}')

    def save(self, connection=None):
        self._validate()
        columns = tuple(f.name for f in fields(self) if f.name != 'id')
        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute(f"INSERT INTO events ({', '.join(columns)}) VALUES ({', '.join(['%s']*len(columns))})", tuple(getattr(self, c) for c in columns))
            event_id = cursor.lastrowid
        self.id = event_id

    def update(self, connection=None):
        """Save changes to an existing event."""
        self._validate_id(self.id, "event ID")
        self._validate()

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:
            cursor.execute("""
                UPDATE events
                SET
                    type_id = %s,
                    location = %s,
                    event_date = %s,
                    status = %s,
                    attendance = %s,
                    volunteers = %s,
                    event_budget = %s,
                    volunteers_needed = %s,
                    volunteer_hours = %s,
                    impact = %s,
                    money_donated = %s,
                    current_budget = %s,
                    current_costs = %s,
                    total_donation_count = %s,
                    dietary_restrictions = %s,
                    food_preferences = %s
                WHERE id = %s
            """, (
                self.type_id,
                self.location,
                self.event_date,
                self.status,
                self.attendance,
                self.volunteers,
                self.event_budget,
                self.volunteers_needed,
                self.volunteer_hours,
                self.impact,
                self.money_donated,
                self.current_budget,
                self.current_costs,
                self.total_donation_count,
                self.dietary_restrictions,
                self.food_preferences,
                self.id
            ))

    @staticmethod
    def get_for_update(event_id, connection):
        Event._validate_id(event_id, 'event ID')
        if connection is None or not connection.in_transaction:
            raise ValueError('Active transaction required')
        with user_cursor(connection=connection, dictionary=True) as cursor:
            cursor.execute('SELECT * FROM events WHERE id=%s FOR UPDATE', (event_id,))
            row = cursor.fetchone()
        return Event(**row) if row else None

    def update(self, connection):
        self._validate()
        self._validate_id(self.id, 'event ID')
        if connection is None or not connection.in_transaction:
            raise ValueError('Active transaction required')
        columns = tuple(f.name for f in fields(self) if f.name != 'id')
        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute('UPDATE events SET '+', '.join(c+'=%s' for c in columns)+' WHERE id=%s', tuple(getattr(self,c) for c in columns)+(self.id,))

    _SELECT = '''SELECT e.id,e.type_id,e.location,e.event_date AS date,e.status,e.status AS statusSlug,
        e.attendance,e.volunteers,e.event_budget AS eventBudget,e.volunteers_needed AS volunteersNeeded,
        e.volunteer_hours AS volunteerHours,e.impact,e.money_donated AS moneyDonated,
        e.current_budget AS currentBudget,e.current_costs AS currentCosts,e.total_donation_count AS totalDonationCount,
        e.dietary_restrictions AS dietaryRestrictions,e.food_preferences AS foodPreferences,
        t.name AS typeName,t.slug AS typeSlug FROM events e JOIN event_types t ON e.type_id=t.id'''

    @staticmethod
    def get_all(type_id=None,status=None,search='',sort='newest',connection=None):
        query = Event._SELECT+' WHERE 1=1'
        params = []
        if type_id:
            query += ' AND e.type_id=%s'; params.append(type_id)
        if status:
            query += ' AND e.status=%s'; params.append(status)
        if search:
            query += ' AND (e.location LIKE %s OR e.impact LIKE %s OR t.name LIKE %s)'; params.extend([f'%{search}%']*3)
        query += ' ORDER BY e.event_date ASC,e.id ASC' if sort=='oldest' else ' ORDER BY e.event_date DESC,e.id DESC'
        with user_cursor(connection=connection,dictionary=True) as cursor:
            cursor.execute(query,tuple(params)); return cursor.fetchall()

    @staticmethod
    def get_by_id(event_id,connection=None):
        Event._validate_id(event_id,'event ID')
        with user_cursor(connection=connection,dictionary=True) as cursor:
            cursor.execute(Event._SELECT+' WHERE e.id=%s',(event_id,)); return cursor.fetchone()

    @staticmethod
    def get_types(connection=None):
        with user_cursor(connection=connection,dictionary=True) as cursor:
            cursor.execute('SELECT id,name,slug FROM event_types ORDER BY name'); return cursor.fetchall()

    @staticmethod
    def get_public(type_id=None,status=None,search='',sort='newest',event_id=None,connection=None):
        query = '''SELECT e.id,e.type_id,e.location,e.event_date AS date,e.status,e.status AS statusSlug,
            t.name AS typeName,t.slug AS typeSlug FROM events e JOIN event_types t ON e.type_id=t.id WHERE 1=1'''
        params=[]
        for column,value in [('e.type_id',type_id),('e.status',status),('e.id',event_id)]:
            if value is not None:
                query += ' AND '+column+'=%s'; params.append(value)
        if search:
            query += ' AND (e.location LIKE %s OR t.name LIKE %s)'; params.extend([f'%{search}%']*2)
        query += ' ORDER BY e.event_date ASC,e.id ASC' if sort=='oldest' else ' ORDER BY e.event_date DESC,e.id DESC'
        with user_cursor(connection=connection,dictionary=True) as cursor:
            cursor.execute(query,tuple(params)); return cursor.fetchall()

    @staticmethod
    def save_type(name,slug,connection,type_id=None):
        if connection is None or not connection.in_transaction:
            raise ValueError('Active transaction required')
        with user_cursor(connection=connection,write=True) as cursor:
            if type_id is None:
                cursor.execute('INSERT INTO event_types (name,slug) VALUES (%s,%s)',(name,slug)); return cursor.lastrowid
            Event._validate_id(type_id,'event type ID')
            cursor.execute('UPDATE event_types SET name=%s,slug=%s WHERE id=%s',(name,slug,type_id)); return type_id
