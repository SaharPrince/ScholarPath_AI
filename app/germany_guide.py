"""Simple, official-link-backed Germany preparation checklist for Pakistani students."""

GUIDE_VERSION = "2026-12-01"

GERMANY_GUIDE = [
    {
        "id": "choose-course",
        "title": "Step 1 — Choose your course",
        "subtitle": "Start with the university, not an agent.",
        "items": [{
            "title": "Choose a course and check its entry rules",
            "bullets": [
                "Pick a subject and course on the university's official website.",
                "Check that your previous education, grades and language level meet that course's requirements.",
                "Check the deadline and whether the university uses its own portal or uni-assist."
            ],
            "links": [
                {"label": "DAAD — studying in Germany", "url": "https://www.daad.de/en/studying-in-germany/"},
                {"label": "Make it in Germany — study information", "url": "https://www.make-it-in-germany.com/en/study-vocational-training/studying-in-germany"}
            ]
        }]
    },
    {
        "id": "find-scholarship",
        "title": "Step 2 — Find a scholarship",
        "subtitle": "Check the scholarship provider's own rules.",
        "items": [{
            "title": "Check whether the scholarship fits you",
            "bullets": [
                "Check nationality, study level, subject, grades, language, funding and deadline.",
                "Use the provider's official website to confirm the details and application method.",
                "A scholarship is not confirmed until the provider sends you an official award."
            ],
            "links": [
                {"label": "DAAD scholarship database", "url": "https://www.daad.de/en/studying-in-germany/scholarships/"},
                {"label": "Federal Foreign Office — scholarship organisations", "url": "https://www.auswaertiges-amt.de/en/visa-service/buergerservice/faq/01-stipendien/606688"}
            ]
        }]
    },
    {
        "id": "prepare-applications",
        "title": "Step 3 — Prepare and submit applications",
        "subtitle": "Use the exact document list for each course or scholarship.",
        "items": [{
            "title": "Prepare your documents",
            "bullets": [
                "Common documents include your passport, certificates, transcripts, CV and language proof.",
                "A motivation letter, references or research proposal may also be needed. Follow the provider's list.",
                "Submit through the official portal, save the confirmation and keep copies of everything."
            ],
            "links": [
                {"label": "DAAD — application and study information", "url": "https://www.daad.de/en/studying-in-germany/"},
                {"label": "DAAD scholarship database", "url": "https://www.daad.de/en/studying-in-germany/scholarships/"}
            ]
        }]
    },
    {
        "id": "student-visa",
        "title": "Step 4 — Apply for your student visa",
        "subtitle": "Follow the instructions for your location in Pakistan.",
        "items": [{
            "title": "Use the official German visa process",
            "bullets": [
                "After admission, open the German Missions in Pakistan student-visa page and follow its instructions for your region.",
                "Use the Consular Services Portal checklist for your case. Do not rely on old lists shared on social media.",
                "Check the current amount of money you must show for your visa and accepted alternatives on official pages."
            ],
            "links": [
                {"label": "German Missions in Pakistan — student visa", "url": "https://pakistan.diplo.de/pk-en/service/2-study-visa-seite-1676104"},
                {"label": "Federal government — studying visa requirements", "url": "https://www.make-it-in-germany.com/en/visa-recognition/visa-types/studying"}
            ]
        }]
    },
    {
        "id": "money-and-housing",
        "title": "Step 5 — Plan your money and housing",
        "subtitle": "Know the likely costs before making a commitment.",
        "items": [{
            "title": "Make a simple budget and find a room",
            "bullets": [
                "Budget for rent, food, transport, insurance and university fees. Do not rely on finding a job immediately; check current student work rules before accepting work.",
                "Contact your university's international office and student housing service early.",
                "Check the room, landlord and written contract before paying a deposit. If you are under 18, ask your parent or legal guardian to review housing and major payments."
            ],
            "links": [
                {"label": "DAAD — renting and accommodation", "url": "https://www.daad.de/en/studying-in-germany/living-in-germany/renting/"},
                {"label": "German Student Services — student residences", "url": "https://www.studierendenwerke.de/themen/wohnen/studierendenwohnheime"},
                {"label": "Federal government — current student work rules", "url": "https://www.make-it-in-germany.com/en/study-vocational-training/studying-in-germany/work"}
            ]
        }]
    },
    {
        "id": "travel",
        "title": "Step 6 — Get ready to travel",
        "subtitle": "Make travel plans after your visa is issued.",
        "items": [{
            "title": "Prepare for the journey",
            "bullets": [
                "Do not book non-refundable travel before you have the required visa or entry permission.",
                "Check transit rules for every country on your route and your passport.",
                "Keep your passport, visa, admission letter, insurance and accommodation details in your hand luggage."
            ],
            "links": [
                {"label": "German student visa and entry information", "url": "https://www.make-it-in-germany.com/en/visa-recognition/visa-types/studying"}
            ]
        }]
    },
    {
        "id": "arrival",
        "title": "Step 7 — Settle in after arrival",
        "subtitle": "Your university and local student services can guide you.",
        "items": [{
            "title": "Complete the first important tasks",
            "bullets": [
                "Ask your city how to register your address, and complete the registration on time.",
                "Finish university enrolment and arrange the health insurance required by your university.",
                "Contact the local foreigners authority about your residence permit before your entry permission expires."
            ],
            "links": [
                {"label": "Federal guide — housing and address registration", "url": "https://www.make-it-in-germany.com/en/arriving-living/getting-started/housing-registration"},
                {"label": "Federal guide — health insurance", "url": "https://www.make-it-in-germany.com/en/arriving-living/getting-started/health-insurance"}
            ]
        }]
    },
    {
        "id": "stay-safe",
        "title": "Step 8 — Stay safe from scams",
        "subtitle": "Keep control of your applications, money and accounts.",
        "items": [{
            "title": "Check before you trust or pay",
            "bullets": [
                "No agent can guarantee admission, a scholarship, a visa or a special embassy appointment. The German Missions say applications and bookings do not require agents.",
                "If you choose a consultant, check the business and references independently, get a written list of services and fees, and keep your own account. Never share passwords or one-time codes, sign blank forms or pay under pressure.",
                "Verify offers and payment details with the university or scholarship provider using contact information from its official website."
            ],
            "links": [
                {"label": "German Missions in Pakistan — official information and fraud warning", "url": "https://pakistan.diplo.de/service"}
            ]
        }]
    }
]


def get_germany_guide() -> dict:
    """Return a fresh copy so API consumers cannot mutate the module catalogue."""
    import copy

    return {
        "version": GUIDE_VERSION,
        "country": "Germany",
        "audience": "Students planning to travel from Pakistan",
        "sections": copy.deepcopy(GERMANY_GUIDE),
        "notice": "This is a simple starting checklist, not a visa decision. Rules, amounts and local services can change. Confirm current details with the German Missions, your university or the relevant official authority.",
    }
