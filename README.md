# Safety Circles

Safety Circles is a web app for sharing your location with friends and family. You see them on a live map, get a notification when someone arrives somewhere, and can send an SOS that notifies and texts your whole circle.

## What it does

- Accounts with hashed passwords, a lockout after too many wrong passwords, and sign-out on your other devices when you change your password.
- Circles you create yourself. People join with an invite code (the owner approves them) or by being invited by email or phone number. Owners can rename the circle, remove members, make a new code and delete it. Anyone can mute a circle for themselves.
- A live map of the circle with each person's speed and battery level. You can pause sharing whenever you want.
- SOS. It notifies the circle and texts them a Google Maps link to your exact spot. While it's on, the phone uses the best GPS it has. There is also a Call 911 button.
- Places with arrival and departure alerts. You can create, edit and delete them.
- Drives are picked up automatically and kept in a route history, and you can delete your own.
- Notifications with an unread count, plus browser notifications for arrivals, low battery, finished drives and severe weather (US only).

## Running it on your own computer

You need Python 3. It's tested on 3.13.

```
pip install -r backend/requirements.txt
py backend/app.py
```

On Mac or Linux, use `python3` instead of `py`. Then open http://127.0.0.1:5000 and create an account.

Running it only on your own computer has some limits:

- Only you can use it. Other people and your phone can't reach `127.0.0.1`, so anyone who needs to join has to use a copy on a server (see below).
- There's no HTTPS. Browsers allow location and notifications over plain HTTP on `localhost` and nowhere else. If you set `HOST=0.0.0.0` so a phone on your wifi can connect, the phone's browser will refuse to share its location or show notifications, and your password and location will cross the network unencrypted. 
- It stops when your computer sleeps or turns off, meaning no arrival alerts, drives, or SOS texts until it is back online.

## Terminal commands

The file that starts the site also runs admin commands. Run them from the same folder, so they use the same `.env` and database.

```
py backend/app.py listusers              show every account
py backend/app.py createuser             make an account
py backend/app.py deleteuser EMAIL       delete an account and its data
py backend/app.py setpassword EMAIL      set a new password
py backend/app.py testsms PHONE          send a test text
py backend/app.py cleanup                delete old drives and notifications now
py backend/app.py backup [FILE]          save a copy of the database
py backend/app.py help                   list the commands
```

`createuser` asks for anything you leave out (you can also pass `--first`, `--last`, `--email` and `--phone`) and always asks for the password without showing it. `deleteuser` asks you to type yes first, or you can add `--yes`. If the person owns a circle, it goes to another member, or is deleted if they were the only one in it. There's no "forgot password" email, so `setpassword` is how you help someone who's locked out, and it signs them out everywhere else. `cleanup` runs by itself every hour anyway, so you rarely need it. `backup` saves to a dated file in the current folder unless you give it a path. Typing `create-user` instead of `createuser` works too.

## Settings

Settings go in `backend/.env`. Copy `backend/.env.example` to `backend/.env` and fill in what you need. The file is gitignored. Restart the app after changing it.

`HOST` is where the site listens, `127.0.0.1` by default, which means only this computer. Keep it that way when nginx is in front. `PORT` is the port, 5000 by default.

`BEHIND_PROXY=1` goes on when nginx sits in front of the app. The app only sees nginx's connection otherwise, so every visitor would look like `127.0.0.1` and the wrong-password lockout would hit everyone at once. This setting lets it see the real visitor address and whether they used HTTPS.

`COOKIE_SECURE=1` goes on when the site is served over HTTPS. The login cookie is then never sent over plain HTTP, and browsers are told to always use HTTPS for the site. Don't turn it on for plain HTTP, because logging in will stop working.

`CONTACT` is your email. OpenStreetMap and the weather service ask to be able to reach whoever is sending them requests, and this goes in the request headers.

`TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_FROM_NUMBER` are for SOS texts, covered below.

`SAFETYCIRCLES_DATA_DIR` moves the database and secret key somewhere other than `backend/data`.

`SAFETYCIRCLES_SECRET_KEY` is the key that signs the login cookie. If you leave it out, one is made on first run and saved as `backend/data/secret_key`. Don't commit it or share it. If it's replaced, everyone gets logged out.

`DEBUG=1` turns on the Flask debugger, which reloads the page when you edit code. Its error page lets anyone who can reach it run code on your machine, so only use it on your own computer.

## SOS texts

When someone starts an SOS, the rest of the circle gets a notification in the app and a text with a Google Maps link to the exact spot. They get another text when it ends. A phone number is required to sign up. It's saved as `+1` plus ten digits unless it starts with a country code, and two accounts can't share a number.

Texts go out through Twilio. Until you set it up, they're printed in the terminal instead.

1. Make a Twilio account and get a phone number.
2. Put your Account SID, Auth Token and Twilio number in `backend/.env`.
3. Run `py backend/app.py testsms +1YOURNUMBER` to check it.

The app always tries the real message first. If Twilio refuses it for any reason, it sends the template `sms_customer_support` instead (change `TRIAL_TEMPLATE` in `backend/sms.py` to use a different one). A free trial account can only text numbers you've verified in the Twilio console and can only send Twilio's own templates, so on a trial the template is what gets through. It has no name or location in it, so those only show up in the app. Real SOS texts need an upgraded Twilio account, and texting US numbers may also need carrier registration.

While an SOS is on, the browser asks for the best GPS fix and sends a new position every few seconds, even if sharing is paused. It stays on after a page refresh until you turn it off. Starting more than 5 in an hour is blocked, and muting a circle never mutes an SOS. The app doesn't contact emergency services. The Call 911 button just dials from the phone.

## Hosting it on a server with nginx

These steps assume a Linux server you control (Ubuntu here) and a domain name pointed at it. Set up HTTPS. Without it, devices won't share their location.

1. Put the code on the server and install it.

```
sudo apt install python3 python3-venv nginx certbot python3-certbot-nginx
git clone https://github.com/luckycdev/SafetyCircles ~/SafetyCircles
cd ~/SafetyCircles
sudo python3 -m venv venv
sudo venv/bin/pip install -r backend/requirements.txt
cp backend/.env.example .env
```

2. Fill `backend/.env` with at least this, then run `chmod 600 backend/.env`. Add the Twilio settings if you want texts.

```
HOST=127.0.0.1
BEHIND_PROXY=1
COOKIE_SECURE=1
CONTACT=you@yourdomain.com
```

3. Set up nginx. Save this as `/etc/nginx/sites-available/safetycircles` with your own domain, then run `sudo ln -s /etc/nginx/sites-available/safetycircles /etc/nginx/sites-enabled/` and `sudo nginx -t && sudo systemctl reload nginx`.

```
server {
    listen 80;
    server_name safetycircles.yourdomain.com;
    client_max_body_size 1m;

    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

4. Set an A record in your DNS records named safetycircles and pointing to your public ip

5. Get a certificate with `sudo certbot --nginx -d yourdomain.com`. It edits the nginx file for you and renews the certificate on its own.

6. Open ports 80 and 443 (TCP) in the firewall and nothing else. Do not open port 5000 so that it stays private to the server.

7. Make the first account on the site, or with `sudo venv/bin/python backend/app.py createuser`.

The database is `backend/data/safetycircles.db`. Back it up with `py backend/app.py backup` instead of copying the file while the site is running, for example from a daily cron job. Keep a copy of `backend/data/secret_key` too.

To update, run `git pull` and `venv/bin/pip install -r backend/requirements.txt`, then restart the program. New database columns are added on start.

### Local or hosted

Hosting gets you everything the local setup can't. Other people and their phones can join. Location sharing and browser notifications work on phones, because the site is HTTPS. Passwords and locations are encrypted on the way. The alerts and SOS texts keep working while your own computer is off, and the cookie and HSTS protections are switched on. Run locally, you get none of that except on `localhost` itself, where location and notifications work for you alone.

Hosting doesn't change one limit. Since this is a web page and not a phone app, phones pause web pages when the screen locks or the browser goes to the background. A person's location stops updating until they open the page again, and drive detection stops with it. Keeping the page open with the screen on is the reliable way to share.

## Privacy and security

Passwords are stored as salted hashes. Login, password changes and email changes are rate limited, and changing your email needs your password. Every database query uses parameters, anything shown on the page is escaped, and there is a strict Content Security Policy. Requests that come from other websites are refused.

Drives are deleted after 60 days and notifications after 30. Everyone in a circle can see the live location, battery and drive history of the others, and anyone can pause sharing.

A few outside services are involved. Map tiles come from OpenStreetMap and the map library from unpkg. An address you type into a place goes from your browser to OpenStreetMap's search. The server looks up addresses for drive starts and ends with OpenStreetMap, and checks api.weather.gov for severe weather at each person's position about every 10 minutes (US only). Turning off the severe weather setting stops that check for that person.

Signing up with an email that's already taken says so, which tells a visitor that the email has an account. Stopping that would take email verification, which this doesn't have.

## Tests

```
pip install -r requirements-dev.txt
py -m pytest
```

The tests use a temporary database, so the main one is not touched, and they don't send real texts or call outside services. They cover accounts and login security, circles, places and arrival alerts, SOS, notifications, drives, settings, texts and the terminal commands. `requirements-dev.txt` only holds the testing tools, which a server doesn't need.

## Layout

```
backend/app.py          the web server and routes, and it runs the terminal commands
backend/commands.py     the terminal commands
backend/db.py           database queries
backend/tracking.py     locations, arrival alerts, drives, battery and weather
backend/sms.py          SOS texts
backend/config.py       reads the settings from backend/.env
backend/schema.sql      the tables
frontend/               pages, styles and scripts
tests/                  automated tests
```

 Safety Circles is built with Python and Flask (served by waitress), SQLite, plain HTML, CSS and JavaScript, Leaflet for the map, and the browser's Geolocation API.