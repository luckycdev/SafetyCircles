import sms


def set_up_twilio(monkeypatch, outcomes):
    # outcomes: what Twilio says to each try, None meaning it accepted the text
    sent = []

    def fake_post(number, message):
        sent.append(message)
        return outcomes[len(sent) - 1]

    monkeypatch.setattr(sms, "TWILIO_SID", "sid")
    monkeypatch.setattr(sms, "TWILIO_TOKEN", "token")
    monkeypatch.setattr(sms, "TWILIO_FROM", "+15550000000")
    monkeypatch.setattr(sms, "post", fake_post)
    return sent


def test_real_text_goes_first(monkeypatch):
    sent = set_up_twilio(monkeypatch, [None])
    sms.send_one("+15551230000", "Ann sent an SOS")
    assert sent == ["Ann sent an SOS"]


def test_template_is_used_when_the_real_text_fails(monkeypatch):
    sent = set_up_twilio(monkeypatch, [{"message": "anything at all"}, None])
    sms.send_one("+15551230000", "Ann sent an SOS")
    assert sent == ["Ann sent an SOS", sms.TRIAL_TEMPLATE]


def test_failure_of_both_is_only_printed(monkeypatch, capsys):
    set_up_twilio(monkeypatch, [{"message": "bad"}, {"message": "worse"}])
    sms.send_one("+15551230000", "Ann sent an SOS")
    assert "failed" in capsys.readouterr().out


def test_without_twilio_the_text_is_printed(monkeypatch, capsys):
    monkeypatch.setattr(sms, "TWILIO_SID", "")
    sms.send_one("+15551230000", "hello")
    assert "Twilio is not set up" in capsys.readouterr().out


def test_phone_numbers_are_cleaned():
    assert sms.clean_number("(555) 123-4567") == "+15551234567"
    assert sms.clean_number("+44 7700 900123") == "+447700900123"
    assert sms.clean_number("12") is None
    assert sms.clean_number("") is None
