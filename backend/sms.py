# Sends text messages with Twilio. Until the Twilio keys are set (see the
# README) nothing is sent and the message is printed instead.
import base64
import json
import re
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config import TWILIO_FROM, TWILIO_SID, TWILIO_TOKEN

TRIAL_TEMPLATE = "sms_customer_support"  # one of the templates a trial may send


def clean_number(text):
    # Turns what someone typed into +15551234567, or None if it isn't a phone number
    text = str(text or "").strip()
    digits = re.sub(r"\D", "", text)
    if text.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits[0] == "1":
        return "+" + digits
    return None


def maps_link(lat, lng):
    return "https://www.google.com/maps?q=%.6f,%.6f" % (lat, lng)


def post(number, message):
    # Returns None if Twilio took the message, or what went wrong
    url = "https://api.twilio.com/2010-04-01/Accounts/%s/Messages.json" % TWILIO_SID
    body = urlencode({"To": number, "From": TWILIO_FROM, "Body": message}).encode()
    login = base64.b64encode((TWILIO_SID + ":" + TWILIO_TOKEN).encode()).decode()
    request = Request(url, data=body, headers={"Authorization": "Basic " + login})

    try:
        urlopen(request, timeout=10).close()
    except HTTPError as error:
        # Twilio explains what went wrong, for example an unverified trial number
        try:
            return json.load(error)
        except Exception:
            return {"message": "HTTP error %s" % error.code}
    except Exception as error:
        return {"message": str(error)}
    return None


def send_one(number, message):
    if not (TWILIO_SID and TWILIO_TOKEN and TWILIO_FROM):
        print("Text not sent, Twilio is not set up:", number, "-", message)
        return

    problem = post(number, message)

    # If the real text fails for any reason (a trial account only allows Twilio's own
    # templates, for example), send the template instead. It has none of our words,
    # but the person still gets a text.
    if problem:
        print("Text to", number, "failed:", problem.get("message"), "- trying the template")
        problem = post(number, TRIAL_TEMPLATE)
        if problem is None:
            print("Text to", number, "sent as the template, the real message is only in the app")

    if problem:
        print("Text to", number, "failed:", problem.get("message"))


def send_later(numbers, message):
    # Texts everyone in the background so the request doesn't have to wait
    numbers = [n for n in (clean_number(x) for x in numbers) if n]
    if numbers:
        threading.Thread(target=send_all, args=(numbers, message), daemon=True).start()


def send_all(numbers, message):
    for number in numbers:
        send_one(number, message)
