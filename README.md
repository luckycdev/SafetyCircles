# Safety Circles

### Project Overview

Safety Circles is a web-based personal safety application that helps users share their location with trusted contacts and send emergency alerts.

---

### Instructions to run the app
1. Install Python
2. Run `pip install -r backend/requirements.txt`
3. Modify backend/config.py if you need to
4. Run `py backend/app.py`
5. View the app at `127.0.0.1:5000` (5000 may be different if you changed config.py)

The first run creates `backend/data/safetycircles.db` with example data. The first page is a login page: create an account, or press **Try the demo** to sign in as John, who has the example circles, or **Log in as Vincent** to see an SOS from the other side (use a private window if John is open in the same browser). New accounts start with no circles. Passwords are saved only as salted hashes, and the example accounts have no password, so the demo button is the only way into them. The key that signs the login cookie is made on the first run and saved in `backend/data/secret_key` (not committed). Set `COOKIE_SECURE = True` in config.py when you serve the site over HTTPS, and `DEMO_LOGIN = False` to remove the demo button. John's location, speed and battery come from your browser, so allow location access. The example people (Vincent, Jessica, Victoria) don't move, so Settings has demo buttons that move them to try the notifications. Demo drives are added to the route history on startup. Drives older than 60 days are deleted automatically. If you change an existing table in `schema.sql`, delete the .db file so it is rebuilt. Delete the .db file to reset it.

### SOS texts

When someone starts an SOS, the other members of the circle get an in-app notification and a text message with a Google Maps link to the exact spot. They get another text when the SOS ends. A phone number is required to create an account, and a number is saved as +1 and ten digits unless it starts with a country code. Texts are sent with Twilio, and until you set it up the text is printed in the terminal instead.

1. Make a free Twilio account and get a phone number.
2. Copy `backend/.env.example` to `backend/.env` and fill in your Account SID, Auth Token and Twilio number. The `.env` file is not committed. Restart the app after changing it.

A free trial account can only text numbers you have verified in the Twilio console, and it can only send Twilio's own template messages, not custom text. When Twilio refuses the real message, the app sends the template `sms_customer_support` instead (change `TRIAL_TEMPLATE` in `sms.py` to use another one). That text has no name or location, so those are only in the app. Real SOS texts need an upgraded account, and sending to US numbers may also need carrier registration.

While an SOS is on, the browser asks for the best GPS fix and sends a new location every few seconds, even if sharing is paused. The SOS stays on after a page refresh until it is deactivated. Starting more than 5 SOS alerts in an hour is blocked.

To test texts with your own phone, put `DEMO_PHONE=+1...` in `backend/.env`. When the app starts it gives that number to the example user Vincent, so an SOS from John in the Family circle texts you.

### Circles

The **Manage** button next to the circle list opens the circle panel. Anyone can create a circle and becomes its owner. Other people get in two ways: with the circle's invite code (the owner has to approve them), or a member invites their account by email or phone number (they have to accept). Members can see who is in the circle, invite people and leave. The owner can also remove members, make a new invite code, rename the circle and delete it, which deletes its places and alerts too. The owner can't leave, only delete. Every step sends a notification. Older databases get the invite codes and the new table added on start, so the .db file does not need to be deleted.

### Security

- Passwords are hashed, logins are rate limited, and changing your password signs out your other devices.
- Changing your email needs your current password.
- Requests from other websites are refused, and the site sends a Content Security Policy plus other safety headers.
- All database queries use parameters, and everything shown on the page is escaped.
- The site only listens on this computer by default. Settings go in `backend/.env`:
  - `HOST=0.0.0.0` lets other devices on your network connect (only use this on a network you trust)
  - `DEBUG=1` turns on the Flask debugger (only for development, never on a network)
  - `COOKIE_SECURE=1` once the site is served over HTTPS
- Before a real deployment: serve it over HTTPS, set `DEMO_LOGIN = False` in `config.py`, and use a real web server instead of `app.run`.
- Run `pip install -r backend/requirements.txt` again, the Flask versions were updated for security fixes.

### Technology Stack

Backend: Python

Backend Framework: Flask

Frontend: HTML, CSS and JavaScript

Location Services: Browser Geolocation API

Version Control: GitHub

### Main Features

User registration and login.

Create and manage trusted safety circles.

Share real-time location with trusted contacts.

Send emergency SOS alerts.

Display user location on an interactive map.

Manage location-sharing and notification settings.

Notifications show an unread count, can be cleared, and are deleted after 30 days.

Places can be edited as well as created. Arrival and departure alerts wait until someone is a little past a place's edge before saying they left, so a jumpy GPS doesn't repeat them.

Any circle can be muted for yourself (arrivals, low battery, drives). SOS alerts always come through.

You can delete your own finished drives from your route history.

### Development Goals

Set up the Python Flask backend.

Build the initial frontend interface.

Integrate an interactive map.

Implement location-sharing functionality.

Develop emergency alert features.

### Project Status

Initial development and project setup.