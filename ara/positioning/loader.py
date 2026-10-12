"""Positioning knowledge base loader.

Sources: the markdown files in ara/positioning/kb/ (seeded from context/positioning/research_notes.md, every claim with a
URL) plus context/positioning/banned_words.txt. No network, no model calls, no cost. Nothing here is inferred: proof
points are parsed from the first table in proof.md; two curated non-customer entries (slugs "enterprise" and
"guarantee") are added so objection routing has something to cite.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ara.config import settings

log = logging.getLogger(__name__)

KB_DIR = Path(__file__).resolve().parent / "kb"
BANNED_WORDS_PATH = settings.context_dir / "positioning" / "banned_words.txt"

__all__ = ["BANNED_WORDS_PATH", "KB", "KB_DIR", "ProofPoint", "customer_names", "load_kb", "proof_for", "tokens"]


@dataclass(frozen=True)
class ProofPoint:
    slug: str
    customer: str
    industry: str
    use_case: str
    metric: str
    url: str

    @property
    def is_customer(self) -> bool:
        return self.industry != "cognition"

    def one_line(self) -> str:
        if not self.is_customer:
            return f"{self.customer}: {self.use_case}; {self.metric} ({self.url})"
        return f"{self.customer} ({self.industry}): {self.use_case}; result: {self.metric} ({self.url})"


@dataclass
class KB:
    version: str
    positioning: str
    framing: str
    products: str
    use_cases: str
    proof_points: dict[str, ProofPoint]
    roi: str
    enterprise: str
    pricing: str
    partners: str
    competitors: str
    banned_claims: list[str]
    banned_words: list[str]
    raw: dict[str, str] = field(default_factory=dict)
    logo_only: list[str] = field(default_factory=list)
    use_case_map: list[tuple[list[str], list[str]]] = field(default_factory=list)


# Non-customer proof entries used for objection routing. Facts and URLs come from enterprise.md / roi.md.
_CURATED: dict[str, ProofPoint] = {
    "enterprise": ProofPoint(
        slug="enterprise", customer="Cognition", industry="cognition",
        use_case="SOC 2 Type 2, ISO/IEC 27001:2022, single-tenant VPC via AWS PrivateLink or IPSec, customer managed "
                 "keys, zero data retention enforced with model providers, every session in its own VM, Okta/Entra/SAML/SCIM",
        metric="FedRAMP High In-Process since 2026-07-13; AWS Marketplace and dedicated VPC in the customer's region",
        url="https://docs.devin.ai/enterprise/deployment/overview.md"),
    "guarantee": ProofPoint(
        slug="guarantee", customer="Cognition", industry="cognition",
        use_case="$10M AI Productivity Guarantee: if Devin delivers less engineering value than you're paying for, "
                 "Cognition will fund your usage up to $10M until it does",
        metric="usage dashboards track productive engineering hours per session",
        url="https://cognition.com/blog/ai-guarantee"),
}

_STOP = {"a", "an", "the", "and", "or", "of", "to", "for", "in", "on", "via", "with", "from", "by", "at", "is", "as",
         "->", "+", "org", "role", "new", "program", "team", "teams"}


def tokens(s: str | None) -> set[str]:
    if not s:
        return set()
    return {t for t in re.findall(r"[a-z0-9][a-z0-9.+#-]*", s.lower()) if t not in _STOP and len(t) > 1}


def _read(name: str) -> str:
    p = KB_DIR / name
    return p.read_text() if p.exists() else ""


def _parse_proof_table(md: str) -> dict[str, ProofPoint]:
    out: dict[str, ProofPoint] = {}
    for line in md.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 6 or cells[0] in ("slug", "") or set(cells[0]) <= {"-"}:
            continue
        slug, customer, industry, use_case, metric, url = cells
        out[slug] = ProofPoint(slug, customer, industry, use_case, metric, url)
    return out


def _parse_logo_only(md: str) -> list[str]:
    m = re.search(r"## Logo-only customers.*?\n(.+?)\n\n", md, re.DOTALL)
    if not m:
        return []
    text = re.sub(r"\([^)]*\)", "", m.group(1))  # drop parentheticals (quotes, urls)
    return [n.strip() for n in text.split(",") if n.strip()]


def _parse_use_case_map(md: str) -> list[tuple[list[str], list[str]]]:
    rows: list[tuple[list[str], list[str]]] = []
    in_table = False
    for line in md.splitlines():
        if line.startswith("| signal / theme"):
            in_table = True
            continue
        if in_table and line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) == 3 and not set(cells[0]) <= {"-"}:
                themes = [t.strip() for t in cells[0].split(",")]
                slugs = [s.strip() for s in cells[2].split(",")]
                rows.append((themes, slugs))
        elif in_table and not line.strip():
            in_table = False
    return rows


def _parse_banned_claims(md: str) -> list[str]:
    return [line[2:].strip() for line in md.splitlines() if line.startswith("- ")]


def _load_banned_words(path: Path = BANNED_WORDS_PATH) -> list[str]:
    if not path.exists():
        return []
    words = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            words.append(line.lower())
    return words


@lru_cache(maxsize=1)
def load_kb() -> KB:
    manifest = json.loads(_read("manifest.json") or "{}")
    files = manifest.get("files") or [p.name for p in sorted(KB_DIR.glob("*.md"))]
    raw = {f: _read(f) for f in files}
    proof = _parse_proof_table(raw.get("proof.md", ""))
    proof.update(_CURATED)
    kb = KB(
        version=manifest.get("version", "unversioned"),
        positioning=raw.get("positioning.md", ""),
        framing=raw.get("framing.md", ""),
        products=raw.get("products.md", ""),
        use_cases=raw.get("use_cases.md", ""),
        proof_points=proof,
        roi=raw.get("roi.md", ""),
        enterprise=raw.get("enterprise.md", ""),
        pricing=raw.get("pricing.md", ""),
        partners=raw.get("partners.md", ""),
        competitors=raw.get("competitors.md", ""),
        banned_claims=_parse_banned_claims(raw.get("banned_claims.md", "")),
        banned_words=_load_banned_words(),
        raw=raw,
        logo_only=_parse_logo_only(raw.get("proof.md", "")),
        use_case_map=_parse_use_case_map(raw.get("use_cases.md", "")),
    )
    log.info("positioning KB %s loaded: %d proof points, %d banned words", kb.version, len(proof), len(kb.banned_words))
    return kb


def customer_names(kb: KB) -> set[str]:
    """Every customer name a draft may mention (proof table + logo-only + Cognition/Devin)."""
    names = {p.customer for p in kb.proof_points.values()} | set(kb.logo_only) | {"Cognition", "Devin"}
    # short forms: "Itau Unibanco" -> "Itau"; "Evinova (AstraZeneca)" -> both
    for p in list(kb.proof_points.values()):
        for part in re.split(r"[()/]", p.customer):
            part = part.strip()
            if part and part.lower() not in ("via cognizant", "unnamed top-10 automaker"):
                names.add(part)
                names.add(part.split(" ")[0])
    return {n for n in names if len(n) > 2}


_OBJECTION_ROUTES: list[tuple[set[str], str]] = [
    ({"security", "secure", "compliance", "soc", "soc2", "iso", "data", "privacy", "governance", "risk", "fedramp",
      "vpc", "tenant", "retention", "ip", "audit", "legal", "procurement"}, "enterprise"),
    ({"cost", "price", "pricing", "expensive", "budget", "roi", "value", "acu", "acus", "spend", "afford"}, "guarantee"),
]
_PRIOR_TOOL = {"copilot", "cursor", "claude", "tool", "tools", "already", "existing", "windsurf", "codeium", "tabnine",
               "factory", "augment", "incumbent", "vendor"}


def _industry_match(p: ProofPoint, industry: str | None) -> bool:
    if not industry:
        return False
    it, pt = tokens(industry), tokens(p.industry)
    return bool(it & pt)


def proof_for(use_case: str | None, industry: str | None, objection: str | None,
              kb: KB | None = None) -> ProofPoint | None:
    """Pick the single best proof point for a draft.

    security objection -> enterprise facts; cost objection -> the guarantee; prior-tool objection -> wpp or modal;
    otherwise match the use case (via the use_cases.md mapping table, then token overlap), then the industry.
    """
    kb = kb or load_kb()
    pp = kb.proof_points
    if objection:
        ot = tokens(objection)
        for keys, slug in _OBJECTION_ROUTES:
            if ot & keys and slug in pp:
                return pp[slug]
        if ot & _PRIOR_TOOL:
            for slug in ("wpp", "modal"):
                if slug in pp and (_industry_match(pp[slug], industry) or slug == "wpp"):
                    return pp[slug]
    customers = [p for p in pp.values() if p.is_customer]
    if use_case:
        ut = tokens(use_case)
        # 1. mapping table rows: whole-phrase match first, then token overlap
        ul = use_case.lower()
        for pass_no in (0, 1):
            for themes, slugs in kb.use_case_map:
                if pass_no == 0:
                    hit = any(t.lower() in ul for t in themes)
                else:
                    hit = bool(ut & set().union(*(tokens(t) for t in themes)))
                if hit:
                    cands = [pp[s] for s in slugs if s in pp]
                    if cands:
                        for c in cands:
                            if _industry_match(c, industry):
                                return c
                        return cands[0]
        # 2. token overlap with use_case text (+ industry tie-break)
        scored = []
        for p in customers:
            score = len(ut & tokens(p.use_case)) + 0.5 * len(ut & tokens(p.metric))
            if score > 0:
                scored.append((score + (0.75 if _industry_match(p, industry) else 0), p))
        if scored:
            scored.sort(key=lambda x: -x[0])
            return scored[0][1]
    if industry:
        for p in customers:
            if _industry_match(p, industry):
                return p
    return None
