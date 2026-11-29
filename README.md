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

The first run creates `backend/data/safetycircles.db` with example data. The first page is a login page: create an account, or press **Try the demo** to sign in as John, who has the example circles. New accounts start with no circles. Passwords are saved only as salted hashes, and the example accounts have no password, so the demo button is the only way into them. The key that signs the login cookie is made on the first run and saved in `backend/data/secret_key` (not committed). Set `COOKIE_SECURE = True` in config.py when you serve the site over HTTPS, and `DEMO_LOGIN = False` to remove the demo button. John's location, speed and battery come from your browser, so allow location access. The example people (Vincent, Jessica, Victoria) don't move, so Settings has demo buttons that move them to try the notifications. Demo drives are added to the route history on startup. Drives older than 60 days are deleted automatically. If you change an existing table in `schema.sql`, delete the .db file so it is rebuilt. Delete the .db file to reset it.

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

### Development Goals

Set up the Python Flask backend.

Build the initial frontend interface.

Integrate an interactive map.

Implement location-sharing functionality.

Develop emergency alert features.

### Project Status

Initial development and project setup.