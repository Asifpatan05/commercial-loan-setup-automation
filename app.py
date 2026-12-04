"""Loan setup page. Start it from the repo root with:

    streamlit run app.py

Layout only: every value, format and flag comes from page_data.py, which reads
out/loan_rows.csv, out/review_queue.csv and out/review_status.csv.
"""

import pandas as pd
import streamlit as st

import page_data as pdata

st.set_page_config(page_title="Loan Setup", layout="wide")
st.title("Loan Setup")

try:
    rows = pdata.load_rows()
    queue = pdata.load_queue()
    status = pdata.load_status()
    texts = pdata.load_agreement_texts()
except (OSError, pdata.PageDataError) as e:
    st.error(f"Can't load the pipeline files: {e}. Run python extract.py, then python review_queue.py.")
    st.stop()

# ---------------------------------------------------------------- picker
option = st.selectbox(f"Agreement ({len(rows)})", pdata.agreement_options(rows))
aid = pdata.agreement_id_of(option)
row = rows[aid]

# ---------------------------------------------------------------- setup row
st.subheader(f"Setup row: {aid}")
for f in pdata.setup_row(row):
    label_col, value_col = st.columns([1, 3])
    label_col.markdown(f"**{f.label}**")
    with value_col:
        if f.error:
            st.error(f"{f.value}: {f.error}" if f.value else f.error)
        elif f.grid is not None:
            st.markdown(f"Pricing grid, {len(f.grid)} levels (leverage at or above the threshold, in bps):")
            st.table(pd.DataFrame(f.grid, columns=["leverage_threshold", "margin_bps"]).set_index(
                pd.Index([f"Level {i}" for i in range(1, len(f.grid) + 1)])))
        else:
            st.markdown(f.value)
        if f.warning:
            st.warning(f.warning)

# ---------------------------------------------------------------- flags
flags = pdata.build_flags(aid, queue, status, texts)
st.subheader("Review flags")
st.caption("Every review queue line for this agreement. Real problems (queue steps 1-3, or a quote not "
           "found in the agreement) are listed first. source_quote is the full sentence from the agreement. "
           "Keyed agreements add key_value, the hand-checked key value from review_queue.py --key: "
           f"'{pdata.AWAITING_KEY}' until the key is loaded, and '{pdata.MISMATCH}' when it differs "
           "from the extracted value.")

groups = [
    ("problem", "Real problems (queue steps 1-3, or source_quote_found)"),
    ("awaiting_answer_key", "Awaiting the answer key (queue step 4): no matching hand-checked key yet, "
                            "so these fields haven't earned auto-accept"),
    ("other", "Other queue lines (steps 5-6)"),
]
for group, title in groups:
    lines = [fl for fl in flags if fl["group"] == group]
    if not lines:
        if group == "problem":
            st.success("No real problems for this agreement.")
        continue
    st.markdown(f"**{title}** ({len(lines)})")
    columns = pdata.flag_columns(lines)
    st.table(pd.DataFrame([{c: fl[c] for c in columns} for fl in lines]).set_index("field_name"))
    mismatched = [fl["field_name"] for fl in lines if fl.get("key_mismatch")]
    if mismatched:
        st.error(f"key_value differs from extracted_value: {', '.join(mismatched)}")

# ---------------------------------------------------------------- review actions
st.subheader("Review a flag")
fields = [fl["field_name"] for fl in flags]
if fields:
    with st.form("review"):
        field = st.selectbox("Field", fields, format_func=lambda f: next(
            f"{f} ({fl['review_status']}, {fl['failed_check'] or 'no failed check'})"
            for fl in flags if fl["field_name"] == f))
        action = st.radio("Decision", ["confirmed", "corrected"], horizontal=True,
                          help="confirmed: the extracted value is right. corrected: enter the right value.")
        corrected = st.text_input("Corrected value (only for corrected)",
                                  help="Commitment as whole USD, dates YYYY-MM-DD, ratios like 3.50 or 'none'.")
        reviewer = st.text_input("Your name (required)")
        if st.form_submit_button("Save"):
            try:
                saved = pdata.save_status(aid, field, action, reviewer, corrected)
            except pdata.PageDataError as e:
                st.error(str(e))
            else:
                st.session_state["saved"] = (f"Saved to out/review_status.csv: {aid} {field} "
                                             f"{saved['review_status']} by {saved['reviewer']}"
                                             + (f" -> {saved['corrected_value']}" if saved["corrected_value"] else ""))
                st.rerun()
if "saved" in st.session_state:
    st.success(st.session_state.pop("saved"))

corrections = [fl for fl in flags if fl["corrected_value"]]
if corrections:
    st.markdown("**Corrected values** (key these, not the extracted value)")
    st.table(pd.DataFrame([{k: fl[k] for k in ("field_name", "extracted_value", "corrected_value", "reviewer")}
                           for fl in corrections]).set_index("field_name"))
