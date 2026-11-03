"""
app/matching/formatter.py
─────────────────────────
Helpers for formatting matching rule messages and score summaries.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.matching.context import MatchContext


def format_rule_message(rule_name: str) -> str:
    rule_name = rule_name.strip()
    
    # Extract rule IDs in parentheses, e.g., (30, 31) or (6)
    rule_ids = None
    id_match = re.search(r"\(([^)]+)\)", rule_name)
    if id_match:
        rule_ids = id_match.group(1)
        rule_name = rule_name.replace(id_match.group(0), "").strip()
        
    # Remove any leading "Rules:", "Rule:", "Contact updates:", "HQ (no unit address)" etc.
    prefix_match = re.match(
        r"^(?:Rules?|Contact\s+updates|HQ(?:\s*\(no\s+unit\s+address\))?):\s*",
        rule_name,
        re.IGNORECASE
    )
    if prefix_match:
        rule_name = rule_name[prefix_match.end():].strip()
        
    # Split by em-dash (—) or en-dash (–) or double hyphen (--) or spaced hyphen ( - )
    parts = re.split(r"\s*[—–]|\s+-\s+|\s*--\s*", rule_name, maxsplit=1)
    
    criteria = parts[0].strip()
    resolution = parts[1].strip() if len(parts) > 1 else ""
    
    # Process abbreviations in criteria and resolution
    def clean_text(text: str) -> str:
        if not text:
            return ""
        text = re.sub(r"\bcontacts?\s+names?\b", "Contact Name", text, flags=re.IGNORECASE)
        text = re.sub(r"\bcontacts\b", "Contact Names", text, flags=re.IGNORECASE)
        text = re.sub(r"\bcontact\b", "Contact Name", text, flags=re.IGNORECASE)
        text = re.sub(r"\bco\s+names?\b", "Company Name", text, flags=re.IGNORECASE)
        text = re.sub(r"\bco\b", "Company", text, flags=re.IGNORECASE)
        text = re.sub(r"\bfr\s+names?\b", "Franchisee Name", text, flags=re.IGNORECASE)
        text = re.sub(r"\bfr\b", "Franchisee", text, flags=re.IGNORECASE)
        text = re.sub(r"\baddr\b", "Address", text, flags=re.IGNORECASE)
        
        # Capitalize first letter
        if text:
            text = text[0].upper() + text[1:]
        return text.strip()
        
    cleaned_criteria = clean_text(criteria)
    cleaned_resolution = clean_text(resolution)
    
    bullets = []
    if rule_ids:
        bullets.append(f"• **Decision Rule**: Rule {rule_ids}")
    
    if cleaned_criteria:
        bullets.append(f"• **Match Criteria**: {cleaned_criteria}")
        
    if cleaned_resolution:
        bullets.append(f"• **Resolution**: {cleaned_resolution}")
        
    return "\n".join(bullets)


def build_review_reason(ctx: MatchContext, prefix: str = "", rule_fired: bool = False) -> str:
    top = ctx.ai_candidates[0] if ctx.ai_candidates else (ctx.db[0] if ctx.db else None)
    
    bullets = []
    if top:
        # Address
        addr_score = ctx.addr_scores.get(top.match_key, 0)
        addr_thresh = ctx.thresholds.address
        if addr_score >= addr_thresh:
            bullets.append(f"• Address matching score is {addr_score}%, which is equal or greater than the threshold of {addr_thresh}%.")
        else:
            bullets.append(f"• Address matching score is {addr_score}%, which is less than the threshold of {addr_thresh}%.")
            
        # Company
        co_unit_score = getattr(ctx, "unit_company_scores", {}).get(top.match_key, 0)
        co_fr_score = getattr(ctx, "franchisee_company_scores", {}).get(top.match_key, 0)
        co_score = max(co_unit_score, co_fr_score)
        co_thresh = ctx.thresholds.company
        if co_score >= co_thresh:
            bullets.append(f"• Company matching score is {co_score}%, which is equal or greater than the threshold of {co_thresh}%.")
        else:
            bullets.append(f"• Company matching score is {co_score}%, which is less than the threshold of {co_thresh}%.")
            
        # Contact
        ct_score = ctx.contact_scores.get(top.match_key, 0)
        ct_thresh = ctx.thresholds.contact
        if ct_score >= ct_thresh:
            bullets.append(f"• Contact matching score is {ct_score}%, which is equal or greater than the threshold of {ct_thresh}%.")
        else:
            bullets.append(f"• Contact matching score is {ct_score}%, which is less than the threshold of {ct_thresh}%.")
            
        # Contact vs Franchisee
        cvf_score = ctx.contact_vs_franchisee_scores.get(top.match_key, 0)
        if cvf_score >= ct_thresh:
            bullets.append(f"• Contact to Franchisee matching score is {cvf_score}%, which is equal or greater than the threshold of {ct_thresh}%.")
        else:
            bullets.append(f"• Contact to Franchisee matching score is {cvf_score}%, which is less than the threshold of {ct_thresh}%.")
            
        # Company vs Franchisee
        co_fr_cvf = ctx.company_vs_franchisee_scores.get(top.match_key, 0)
        if co_fr_cvf >= co_thresh:
            bullets.append(f"• Company to Franchisee matching score is {co_fr_cvf}%, which is equal or greater than the threshold of {co_thresh}%.")
        else:
            bullets.append(f"• Company to Franchisee matching score is {co_fr_cvf}%, which is less than the threshold of {co_thresh}%.")

    matched = ", ".join(filter(None, [
        "address" if ctx.addr_matches else "",
        "company" if ctx.company_matches else "",
        "franchisee" if ctx.franchisee_matches else "",
        "contact" if ctx.contact_matches else "",
    ])) or "no fields"
    
    n = len(ctx.ai_candidates)
    
    lines = []
    if prefix:
        lines.append(prefix)
        
    if not rule_fired:
        main_reason = (
            f"• **Status**: No matching rule triggered\n"
            f"• **Reason**: No pre-defined rule matched because the matching fields ({matched}) "
            f"did not satisfy the exact combinations required for auto-resolution."
        )
        lines.append(main_reason)
        
    if bullets:
        lines.append("Fuzzy Match details against candidate:")
        lines.extend(bullets)
        
    return "\n".join(lines)
