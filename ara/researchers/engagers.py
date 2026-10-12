"""Deterministic classification of people who engage with posts (reactors, commenters).

Sources: none (pure functions over strings). Cost: zero. Nothing here is inferred by a model; the
role class is a regex decision over name, headline, title and company, in a fixed precedence:
seller > recruiter > media > eng_leader > practitioner > other. A seller at a vendor is prospecting,
not a relationship, so sellers are classified before anything else (a "VP Sales Engineering" is a
seller, whatever the word "engineering" says).

Ideas lifted from GTM OS lib/not-buyers.ts (word-bounded seller regex, case-sensitive AE/SDR/BDR/CRO)
and MidboundAppCedarCopilot src/icp.js (company from headline via "at X" / "@ X" / "| X").
"""
from __future__ import annotations

import re
from typing import Literal

__all__ = ["RoleClass", "classify_engager", "company_from_headline", "normalize_company"]

RoleClass = Literal["practitioner", "eng_leader", "seller", "recruiter", "media", "other"]

# --- sellers: anyone who sells for a living, whoever employs them ---
_SELLER = re.compile(
    r"\b(sales|selling|account executive|account exec|enterprise account|strategic account|account manager|"
    r"account director|customer success|client (partner|director|executive)|sdr|bdr|business development|"
    r"biz ?dev|partnerships?|partner manager|channel (sales|manager|director|partner)|head of channel|alliances|"
    r"chief revenue|revenue (officer|leader|operations)|\brevops\b|\bgtm\b|go[\s-]?to[\s-]?market|growth (lead|manager|director)|"
    r"pre-?sales|solutions? consultant|sales engineer|solutions? engineer|demand generation|"
    r"helping (companies|teams|businesses|enterprises|organizations|organisations|leaders|ctos|cios|engineering teams))\b",
    re.I,
)
_SELLER_CASE = re.compile(r"\b(AE|SDR|BDR|CRO|CSM)\b")

# --- recruiters / staffing ---
_RECRUITER = re.compile(
    r"\b(recruit(er|ing|ment)|talent (acquisition|partner|sourcer|sourcing|lead|manager|scout)|sourcing (specialist|partner|lead)|"
    r"\bsourcer\b|staffing|headhunter|head-hunter|executive search|people (operations|partner)|hr business partner|"
    r"technical sourcer|hiring)\b",
    re.I,
)

# --- media / analysts / hosts ---
_MEDIA = re.compile(
    r"\b(journalist|editor(-in-chief)?|reporter|correspondent|columnist|podcast (host|producer)|host of|newsletter|"
    r"author of|keynote speaker|content creator|influencer|youtuber|\bpress\b|news anchor)\b",
    re.I,
)
_ANALYST_FIRM = re.compile(r"\b(gartner|forrester|idc|451 research|redmonk|constellation research|hfs research|everest group)\b", re.I)
_ANALYST = re.compile(r"\banalyst\b", re.I)

# --- engineering leaders ---
_ENG_LEADER = re.compile(
    r"\b(cto|cio|ciso|chief (technology|information|digital|data|ai|software|security|technical|information security) officer|"
    r"chief (software |enterprise |technical |technology |security )?architect|"
    r"(svp|evp|vp|vice president|senior vice president|executive vice president|director|senior director|sr\.? director|head|global head|"
    r"general manager|gm)[,.]?\s+(of\s+|-\s+|–\s+)?(global\s+)?(software\s+|cloud\s+|platform\s+|data\s+|ai\s+|ml\s+|security\s+|product\s+)?"
    r"(engineering|technology|technologies|platforms?|cloud|data|ai|artificial intelligence|machine learning|security|infrastructure|"
    r"devops|sre|site reliability|developer (experience|productivity|platform)|architecture|it|information technology|"
    r"digital|transformation|applied ai|r&d|research)\b|"
    r"(engineering|technology|technical|platform|cloud|data|ai|security|it)\s+(director|vp|vice president|executive|leader)|"
    r"engineering manager|director of engineering|head of engineering|head of platform|head of ai)\b",
    re.I,
)

# --- practitioners ---
_PRACTITIONER = re.compile(
    r"\b(engineer(ing)?|developer|programmer|\bsre\b|site reliability|architect|scientist|devops|\bdata\b|machine learning|"
    r"\bml\b|\bai\b|software|platform|cloud|infrastructure|security|technologist|technical lead|tech lead|\bqa\b|quality assurance|"
    r"\bswe\b|backend|frontend|full[- ]?stack|researcher|analytics|dba|database|kubernetes|\bmlops\b|\bllm\b)\b",
    re.I,
)

_COMPANY_SUFFIX = re.compile(
    r"\s*[\(\[]?\b(inc\.?|llc|ltd\.?|limited|corp\.?|corporation|co\.?|company|gmbh|plc|s\.?a\.?|pvt\.? ltd\.?|"
    r"nyse:\s*\w+|nasdaq:\s*\w+|yc\s*[swf]\d\d)\b[\)\]]?\.?\s*$",
    re.I,
)
_TRAILING_DESCRIPTOR = re.compile(
    r"\s*(\(|-|–|—|•|·|•|·|,|;|:)\s*(ex[- ]|former|formerly|previously|prev\.?|building|helping|"
    r"passionate|speaker|author|advisor|investor|mentor|founder|views|opinions|we('| a)re hiring|hiring|open to|"
    r"\d+\+? ?(years|yrs)|\#).*$",
    re.I,
)
_LEADING_ROLE_IN_COMPANY = re.compile(r"^(the|a|an)\s+", re.I)


def normalize_company(s: str | None) -> str:
    """Lowercase, strip punctuation and legal suffixes so 'Ford Motor Company' == 'ford motor'."""
    if not s:
        return ""
    s = s.lower()
    s = re.sub(r"[.,'’&()\[\]]", " ", s)
    s = re.sub(r"\b(inc|llc|ltd|limited|corp|corporation|co|company|gmbh|plc|technologies|technology|labs|group|holdings)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _text(*parts: str | None) -> str:
    return " ".join(p for p in parts if p).strip()


def classify_engager(name: str | None, headline: str | None, title: str | None, company: str | None) -> RoleClass:
    """Role class of a reactor or commenter. Deterministic regex; precedence seller > recruiter > media >
    eng_leader > practitioner > other. Title and headline are both consulted; company only helps the media rule
    (analyst at Gartner/Forrester) and is otherwise informational."""
    blob = _text(title, headline)
    if not blob:
        return "other"
    # A company page reacting ("12,345 followers") is not a person.
    if re.fullmatch(r"[\d,.]+[kKmM]?\s+followers", blob.strip(), re.I):
        return "other"
    if _SELLER.search(blob) or _SELLER_CASE.search(blob):
        return "seller"
    if _RECRUITER.search(blob):
        return "recruiter"
    if _MEDIA.search(blob) or (_ANALYST.search(blob) and (_ANALYST_FIRM.search(blob) or _ANALYST_FIRM.search(company or ""))):
        return "media"
    if _ENG_LEADER.search(blob):
        return "eng_leader"
    if _PRACTITIONER.search(blob):
        return "practitioner"
    return "other"


def _clean_company(raw: str) -> str | None:
    c = raw.strip(" \t•·-|,.;:")
    c = re.split(r"['\u2019]s\s", c)[0]  # "GitLab's AI-powered platform" -> "GitLab"
    # Stop at the next separator the headline uses between descriptors.
    c = re.split(r"\s*(\||•|·|•|·|;|\s[-–—]\s|\s/\s)\s*", c)[0]
    c = _TRAILING_DESCRIPTOR.sub("", c)
    c = re.sub(r"\s*\((?:yc|nyse|nasdaq|lse|tsx)[^)]*\)\s*$", "", c, flags=re.I)
    c = _COMPANY_SUFFIX.sub("", c)
    c = c.strip(" \t.,-")
    if not c or len(c) > 48 or len(c) < 2:
        return None
    # "at the moment", "at scale" are not companies.
    if re.fullmatch(r"(the moment|scale|work|home|heart|large|all|present|a startup|stealth( startup| mode)?)", c, re.I):
        return None
    return c


def company_from_headline(headline: str | None) -> str | None:
    """Best-effort employer from a LinkedIn headline. Patterns, in order: 'at X', '@ X', 'X | Title', 'Title | X',
    'Title, X'. Trailing descriptors ('| ex-Google', '(we're hiring)') are stripped. None when nothing is confident."""
    if not headline:
        return None
    h = headline.strip()
    # 1. "... at X" / "... @ X" (first segment only; later segments are usually descriptors)
    first_seg = re.split(r"\s*[|•·•·]\s*", h)[0]
    m = re.search(r"(?:@|\bat\b|\bw/\b|\bwith\b)\s+(?!the\s+(?:moment|heart)\b)([A-Z0-9][^|,•·•·;]*)", first_seg)
    if m:
        c = _clean_company(m.group(1))
        if c:
            return c
    # Same but anywhere in the headline.
    for seg in re.split(r"\s*[|•·•·]\s*", h)[1:]:
        m = re.search(r"(?:@|\bat\b)\s+([A-Z0-9][^|,•·•·;]*)", seg)
        if m:
            c = _clean_company(m.group(1))
            if c:
                return c
    # 2. "Title | X" or "X | Title": the segment without role words and in title case is the company.
    segs = [s.strip() for s in re.split(r"\s*[|•·•·]\s*", h) if s.strip()]
    if len(segs) >= 2:
        for seg in segs[:3]:
            if _looks_like_company(seg):
                return _clean_company(seg)
    # 3. "Title, X" (one comma, short tail in title case)
    if "," in first_seg and len(segs) == 1:
        tail = first_seg.rsplit(",", 1)[1].strip()
        if _looks_like_company(tail):
            return _clean_company(tail)
    return None


_ROLE_WORDS = re.compile(
    r"\b(engineer|engineering|developer|manager|director|vp|vice president|president|head|chief|officer|lead|leader|"
    r"architect|scientist|analyst|consultant|founder|ceo|cto|cio|ciso|coo|cfo|partner|executive|specialist|intern|"
    r"student|professor|advisor|investor|speaker|author|recruiter|sales|marketing|product|design|designer|researcher|"
    r"enthusiast|evangelist|advocate|coach|mentor|ex-|former|building|helping|passionate|expert|years|experience|"
    r"planning|transformation|analytics|strategy|strategic|operations|management|solutions|consulting|leadership|"
    r"innovation|automation|digital|enterprise|business|growth|delivery|program|project|agile|scrum|certified|"
    r"board|member|architecture|infrastructure|charging|stealth|startup|advisory|freelance|independent|self-employed|"
    r"platforms?|embedded|systems?|services?|operations?|technologies|engineering|products?|"
    r"looking|seeking|available|retired|veteran|alumni|alumnus|community|network|ecosystem|mobility|vehicles?|"
    r"\bsre\b|devops|cloud|data|ai|ml|security|platform|software|technology|mba|phd|candidate|open to|hiring|"
    r"opinions|views|my own)\b",
    re.I,
)


def _looks_like_company(seg: str) -> bool:
    s = seg.strip()
    if not s or len(s) > 48 or len(s.split()) > 5:
        return False
    if _ROLE_WORDS.search(s):
        return False
    if s.startswith("#") or s.startswith("@"):
        return False
    words = s.split()
    caps = sum(1 for w in words if w[:1].isupper() or w.isupper())
    return caps >= max(1, len(words) - 1)
