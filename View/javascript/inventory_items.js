function showNotification(message, type = "success") {
    const box = document.getElementById("notificationBox");
    const text = document.getElementById("notificationMessage");

    text.textContent = message;
    box.className = `notification-box notification-${type}`;
    box.hidden = false;
}

document.getElementById("notificationClose").addEventListener("click", () => {
    document.getElementById("notificationBox").hidden = true;
});