import logging

from telephony.language import LanguageTracker, detect

AR1 = "مرحبا، أريد أن أحجز موعدا مع الطبيب غدا"
AR2 = "هل يمكنكم مساعدتي في تغيير الموعد من فضلكم"
RU = "Здравствуйте, я хотел бы записаться на приём завтра"
EN1 = "Hello, I would like to book an appointment for tomorrow please"
EN2 = "Can you tell me what time you are open on Saturday and Sunday"


def test_detect_scripts_and_latin_languages():
    assert detect(AR1) == "ar"
    assert detect(RU) == "ru"
    assert detect("नमस्ते, मुझे कल के लिए अपॉइंटमेंट चाहिए") == "hi"
    assert detect("我想预约明天的医生") == "zh"
    assert detect("안녕하세요 내일 예약하고 싶습니다") == "ko"
    assert detect("สวัสดีครับ ผมต้องการนัดหมายพรุ่งนี้") == "th"
    assert detect(EN1) == "en"
    assert detect("Bonjour, je voudrais prendre un rendez-vous pour demain") == "fr"
    assert detect("Magandang umaga po, gusto ko po sanang magpa-appointment bukas") == "tl"
    assert detect("Hola, quiero hacer una cita para mañana por favor") == "es"


def test_detect_unsure_is_none():
    assert detect("") is None
    assert detect("1234567890") is None
    assert detect("OK") is None
    assert detect("Smith") is None
    assert detect("Guten Tag, ich möchte einen Termin vereinbaren") is None


def test_one_odd_script_fragment_does_not_flip():
    t = LanguageTracker()
    t.observe_caller(EN1)
    t.observe_caller(RU)
    t.observe_caller(EN2)
    t.observe_caller(RU)
    assert t.established == "en"


def test_two_full_sentences_in_arabic_switch_the_call():
    t = LanguageTracker()
    t.observe_caller(AR1)
    assert t.established == "en"
    t.observe_caller(AR2)
    assert t.established == "ar"


def test_arabic_sentence_with_an_english_company_name_stays_arabic():
    assert detect("أريد التحدث مع شخص من Microsoft بخصوص الفاتورة") == "ar"
    t = LanguageTracker()
    t.observe_caller(AR1)
    t.observe_caller("أريد التحدث مع شخص من Microsoft بخصوص الفاتورة")
    assert t.established == "ar"
    t.observe_caller("Microsoft Office 365 subscription")
    assert t.established == "ar"


def test_short_words_and_digits_never_count():
    t = LanguageTracker()
    for _ in range(5):
        for s in ("yes", "no", "hello", "0501234567", "OK", "نعم", "да"):
            t.observe_caller(s)
    assert t.established == "en"
    t2 = LanguageTracker(default="ar")
    for _ in range(5):
        for s in ("yes", "no", "hello", "0501234567", "OK"):
            t2.observe_caller(s)
    assert t2.established == "ar"


def test_urdu_is_not_taken_for_arabic():
    ur = "میں کل کے لیے ڈاکٹر سے ملاقات کا وقت لینا چاہتا ہوں"
    assert detect(ur) == "ur"
    assert detect(AR1) == "ar"
    assert detect("من می‌خواهم برای فردا از دکتر وقت بگیرم چون گرفتارم") == "fa"
    t = LanguageTracker()
    t.observe_caller(ur)
    t.observe_caller(ur)
    assert t.established == "ur"


def test_ai_reply_in_the_wrong_language_is_reported_only_when_the_caller_has_not_switched(caplog):
    t = LanguageTracker()
    t.observe_caller(EN1)
    with caplog.at_level(logging.INFO, logger="telephony.language"):
        assert t.observe_ai(RU) is True
    assert t.flips == 1
    assert "language_flip established=en spoke=ru" in caplog.text
    assert RU not in caplog.text
    assert t.observe_ai(EN2) is False
    assert t.observe_ai("Да") is False
    assert t.flips == 1
    # The caller has just spoken Arabic (not yet switched): an Arabic reply is not a flip.
    t.observe_caller(AR1)
    assert t.observe_ai("بالطبع، يسعدني مساعدتك في حجز الموعد") is False
    assert t.flips == 1
    # Once the call is Arabic, an English reply is a flip.
    t.observe_caller(AR2)
    assert t.established == "ar"
    assert t.observe_ai(EN2) is True
    assert t.flips == 2


def test_a_caller_who_switches_back_is_followed():
    t = LanguageTracker()
    t.observe_caller(AR1)
    t.observe_caller(AR2)
    assert t.established == "ar"
    t.observe_caller(EN1)
    assert t.established == "ar"
    t.observe_caller(EN2)
    assert t.established == "en"
