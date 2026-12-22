"""Minimal Streamlit UI for ClauseGuard's FastAPI backend."""

import os
import time

import httpx
import streamlit as st

DEFAULT_API_URL = os.environ.get("API_URL", "http://127.0.0.1:8000").rstrip("/")
RISK_COLOR = {"high": "red", "medium": "orange", "low": "green"}


def _headers(api_key: str) -> dict[str, str]:
    return {"X-API-Key": api_key.strip()} if api_key.strip() else {}


def _error_detail(resp: httpx.Response) -> str:
    try:
        return resp.json().get("detail", resp.text)
    except Exception:
        return resp.text or f"HTTP {resp.status_code}"


st.set_page_config(page_title="ClauseGuard", layout="centered")
st.title("ClauseGuard")
st.caption("Contract risk review with playbook scoring and human approval.")

with st.sidebar:
    api_url = st.text_input("API URL", value=DEFAULT_API_URL).rstrip("/")
    api_key = st.text_input("X-API-Key (optional)", type="password")
    if st.button("Check API Health"):
        try:
            h = httpx.get(f"{api_url}/health", timeout=3.0)
            r = httpx.get(f"{api_url}/ready", timeout=3.0)
            st.json({"health": h.json(), "ready": r.json()})
        except Exception as exc:
            st.error(f"API unreachable: {exc}")
    st.markdown(f"[Swagger API Docs]({api_url}/docs)")

uploaded = st.file_uploader("Upload contract (.txt, .pdf, .docx)", type=["txt", "pdf", "docx"])
if st.button("Start Review", type="primary", disabled=uploaded is None):
    try:
        resp = httpx.post(
            f"{api_url}/reviews",
            headers=_headers(api_key),
            files={"file": (uploaded.name, uploaded.getvalue(), uploaded.type or "application/octet-stream")},
            timeout=30.0,
        )
        if resp.status_code == 202:
            st.session_state["review_id"] = resp.json()["review_id"]
            st.rerun()
        else:
            st.error(f"Upload failed ({resp.status_code}): {_error_detail(resp)}")
    except Exception as exc:
        st.error(f"Request error: {exc}")

review_id = st.session_state.get("review_id")
if review_id:
    try:
        res = httpx.get(f"{api_url}/reviews/{review_id}", headers=_headers(api_key), timeout=15.0)
    except Exception as exc:
        st.error(f"Failed to fetch review {review_id}: {exc}")
        st.stop()

    if not res.is_success:
        st.error(f"Error ({res.status_code}): {_error_detail(res)}")
        st.stop()

    data = res.json()
    status = data["status"]
    st.subheader(f"Review `{review_id}` — `{status}`")

    if status == "running":
        with st.spinner("Review in progress..."):
            time.sleep(2)
        st.rerun()

    elif status == "failed":
        st.error(data.get("error") or "Review failed.")

    elif status == "awaiting_approval":
        pending = data.get("pending") or {}
        summary = pending.get("summary") or {}
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("High", summary.get("high", 0))
        c2.metric("Medium", summary.get("medium", 0))
        c3.metric("Low", summary.get("low", 0))
        c4.metric("Needs Attention", len(pending.get("needs_attention") or []))

        for f in pending.get("findings") or []:
            color = RISK_COLOR.get(f["risk"], "gray")
            attn_tag = " · **needs attention**" if f.get("needs_attention") else ""
            st.markdown(
                f":{color}[**{f['risk'].upper()}**] **{f['clause_id']}** (`{f['clause_type']}`) "
                f"— confidence {f['confidence']:.0%}{attn_tag}"
            )
            st.write(f["issue"])
            if f.get("matched_red_flags"):
                st.caption("Flags: " + "; ".join(f["matched_red_flags"]))
            with st.expander("Clause text"):
                st.text(f["clause_text"])

        comment = st.text_input("Reviewer comment (optional)")
        col_approve, col_reject = st.columns(2)
        if col_approve.button("Approve & Build Report", type="primary"):
            d = httpx.post(
                f"{api_url}/reviews/{review_id}/decision",
                headers=_headers(api_key),
                json={"approved": True, "comment": comment or None},
                timeout=15.0,
            )
            if d.status_code == 202:
                st.rerun()
            else:
                st.error(f"Decision failed ({d.status_code}): {_error_detail(d)}")

        if col_reject.button("Reject Review"):
            d = httpx.post(
                f"{api_url}/reviews/{review_id}/decision",
                headers=_headers(api_key),
                json={"approved": False, "comment": comment or None},
                timeout=15.0,
            )
            if d.status_code == 202:
                st.rerun()
            else:
                st.error(f"Decision failed ({d.status_code}): {_error_detail(d)}")

    elif status == "completed":
        st.success("Review completed.")
        report = data.get("report") or ""
        st.markdown(report)
        st.download_button("Download Report (.md)", data=report, file_name=f"{review_id}.md")

    elif status == "rejected":
        st.warning("Review was rejected; no report generated.")
        if data.get("decision"):
            st.json(data["decision"])
