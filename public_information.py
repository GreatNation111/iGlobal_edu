"""Public institutional information shared by HTML and Markdown.

Do not add unverified office locations, support contacts, or policy claims here.
The educational consultation numbers are already published on /services.
"""

SITE_ORIGIN = "https://www.iglobalseducationalservices.org"
SITE_NAME = "iGlobals Educational Services"
SITE_DESCRIPTION = (
    "iGlobals Educational Services provides JUPEB exam preparation in Nigeria, "
    "including faculty-specific study materials, worked examples, past-question "
    "revision resources, an eBook library, educational consultation and iTest exam access."
)
CONSULTANT_PHONE = "+2349136719724"
CONSULTANT_URL = "https://wa.me/2349136719724"
SOCIAL_URL = "https://x.com/iglobalsedu"
REFERRAL_SUPPORT_EMAIL = "iglobalsedu@gmail.com"

ORGANIZATION = {
    "@context": "https://schema.org",
    "@type": "Organization",
    "additionalType": "https://schema.org/EducationalOrganization",
    "@id": SITE_ORIGIN + "/#organization",
    "name": SITE_NAME,
    "description": SITE_DESCRIPTION,
    "url": SITE_ORIGIN + "/",
    "logo": SITE_ORIGIN + "/static/logo.png",
    "sameAs": [SOCIAL_URL],
    "areaServed": {"@type": "Country", "name": "Nigeria"},
    # Only Nigeria is established by the public About page and service contacts.
    # No street address or office location has been verified.
    "address": {"@type": "PostalAddress", "addressCountry": "NG"},
    "email": REFERRAL_SUPPORT_EMAIL,
    "contactPoint": {
        "@type": "ContactPoint",
        "contactType": "educational consultation",
        "telephone": CONSULTANT_PHONE,
        "url": SITE_ORIGIN + "/services#consultants",
        "areaServed": "NG",
        "availableLanguage": "en",
    },
}

CONTACT_SECTIONS = (
    ("Educational consultations",
     "Our consultants can help students understand available JUPEB resources, choose materials for their subject combination, and plan their revision. "
     "The Services page lists the educational consultants and their published WhatsApp contact details."),
    ("Book and account questions",
     "For help choosing a book, identify the title and subject you are interested in from the public library search. "
     "For an existing account or purchase issue, explain what happened and the book name or transaction reference to an official representative. "
     "Never share your password, verification code, full card number or private reading content."),
    ("Official online channels",
     "Use the published consultation contacts or the official iGlobals Educational Services profile on X. "
     "The referral programme directs users with agent-access inquiries to iglobalsedu@gmail.com. For iTest exam-access questions, include the book title and exam package so the representative can understand the issue. "
     "The organisation serves students in Nigeria; a physical office street address is not published on this website."),
)

PRIVACY_SECTIONS = (
    ("Account information and sign-in",
     "When you sign in through iGlobals Central Authentication, the library associates the account identifier, name and email address returned by that service with your library account. "
     "The sign-in process uses session and authentication cookies to connect your browser to the signed-in account. "
     "Account information and purchased materials are not part of the public book catalogue."),
    ("Library activity and payments",
     "The library stores information needed to provide your account features, including books in your library, favorites, notes, reviews, purchases and subscription records. "
     "Payment processing uses Paystack. Purchase records include the book or package, payment amount, transaction reference and payment status used to confirm access. "
     "Use the payment flow shown on the site rather than sending card details or passwords to a consultant. Referral links can set a referral cookie and create purchase attribution and commission records. Authorized institutional referral agents can view the name, email address, book title, purchase date and purchase amount for referred buyers, as part of their dashboard."),
    ("Connected educational services",
     "If you purchase an eligible exam-access package, information required to grant the exam entitlement is sent to iTest. "
     "The optional StudyNeat integration supports a connected learning session when an eligible user chooses to launch it. "
     "Access to account-specific resources depends on the account, ownership and subscription checks in the application. "
     "The public Markdown pages and sitemap do not contain protected reading materials or individual student records."),
    ("Questions about your information",
     "Contact iGlobals Educational Services through the Contact page and explain the information or account issue you want reviewed. "
     "Do not send passwords, one-time codes, payment card numbers, or copies of private educational content in a public post. "
     "If you use a connected service, its own privacy information may also apply. You can review the service and sign-in flows before choosing to use them."),
)
