# app.py - the procurement screen
# Start (developers):  streamlit run app.py
# Pick a product, see which items changed and why, with every reason traced to its file and row.

import re
import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean_company_files  # noqa: E402
import clean_sap_exports    # noqa: E402
import compare              # noqa: E402
import explain              # noqa: E402
import settings             # noqa: E402

st.set_page_config(page_title="Price Change Explainer", page_icon="📈", layout="wide")

CLEAN = settings.work_folder() / "data" / "clean"
COMPARE = settings.work_folder() / "data" / "compare"
ANSWERS = settings.work_folder() / "data" / "answers"
SAP_FILES = ["SAP_EXPORT_BOM.csv", "SAP_EXPORT_COSTED_BOM.csv", "SAP_EXPORT_PRICE_CONDITIONS.csv",
             "SE16_LFA1.txt", "SE16_MARA.txt", "SE16_TCURR.txt"]


# ---------------------------------------------------------------- folder checks (plain words)

def check_exports(folder):
    folder = Path(folder)
    if not folder.is_dir():
        return False, "This folder does not exist."
    found = [f for f in SAP_FILES if (folder / f).exists()]
    missing = [f for f in SAP_FILES if f not in found]
    if "SAP_EXPORT_COSTED_BOM.csv" in missing or "SAP_EXPORT_PRICE_CONDITIONS.csv" in missing:
        return False, f"Found {len(found)} of the {len(SAP_FILES)} SAP export files. Missing: {', '.join(missing)}."
    return True, f"Found {len(found)} of the {len(SAP_FILES)} SAP export files."


def check_company(folder):
    folder = Path(folder)
    if not folder.is_dir():
        return False, "This folder does not exist."
    lists = list((folder / "price_lists").glob("*.xlsx")) if (folder / "price_lists").is_dir() else []
    boms = list((folder / "Old Product Bom").glob("*.xlsx")) if (folder / "Old Product Bom").is_dir() else []
    if not lists or not boms:
        return False, ("Expected a 'price_lists' folder and an 'Old Product Bom' folder with Excel files. "
                       f"Found {len(lists)} price lists and {len(boms)} old BOM files.")
    return True, f"Found {len(lists)} price lists and {len(boms)} old product BOM files."


def browse_button(label, key):
    # Folder picker. Works because the app runs on the user's own computer.
    if st.button(label, key=key):
        try:
            import tkinter
            from tkinter import filedialog
            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            chosen = filedialog.askdirectory()
            root.destroy()
            if chosen:
                st.session_state[key + "_value"] = chosen
        except Exception:
            st.info("The folder picker is not available here; please paste the folder path instead.")


def test_key(key, model):
    # One tiny request: asks OpenAI for the model's details. Costs nothing.
    try:
        from openai import OpenAI
        client = OpenAI(api_key=key, timeout=15, max_retries=0)
        client.models.retrieve(model)
        return True, f"Key accepted, model '{model}' is available."
    except Exception as exc:
        name = type(exc).__name__
        if "Authentication" in name:
            return False, "The key was rejected. Check that you copied the whole key."
        if "NotFound" in name:
            return False, f"The key works but the model '{model}' was not found. Check the model name."
        if "Connection" in name or "Timeout" in name:
            return False, "Could not reach OpenAI. Check the internet connection."
        return False, f"Test failed ({name})."


def key_problem(reason):
    # The key was rejected (revoked, wrong) or the account has no credit left
    return any(x in reason for x in ("AuthenticationError", "insufficient_quota", "PermissionDenied"))


# ---------------------------------------------------------------- settings / first run

def settings_page(first_run):
    if first_run:
        st.title("Welcome - first-time setup")
        st.write("Enter your OpenAI key and choose where the legacy system's files are. "
                 "This is saved only on this computer, in your own user folder.")
    else:
        st.title("Settings")
    if st.session_state.get("key_problem"):
        st.error("The AI service did not accept your key (it may be revoked, wrong, or out of credit). "
                 "Enter a key that works and press Test key. Until then, answers are made without AI.")

    st.subheader("1. AI service key")
    current = settings.masked_key()
    if current:
        st.caption(f"Saved key: {current} (leave the field empty to keep it)")
    key = st.text_input("OpenAI API key", type="password", help="Get a key at https://platform.openai.com/api-keys")
    st.markdown("[Where do I get a key?](https://platform.openai.com/api-keys)")
    with st.expander("Advanced"):
        model = st.text_input("Model", value=settings.get("LLM_MODEL") or "")
        price_in = st.text_input("Price per 1M input tokens (USD)", value=settings.get("LLM_PRICE_INPUT_PER_1M"))
        price_out = st.text_input("Price per 1M output tokens (USD)", value=settings.get("LLM_PRICE_OUTPUT_PER_1M"))
    key_to_test = key or settings.get("LLM_API_KEY") or ""
    if st.button("Test key", disabled=not (key_to_test and model)):
        ok, message = test_key(key_to_test, model)
        st.session_state["key_ok"] = ok
        (st.success if ok else st.error)(message)

    st.subheader("2. Data folders")
    sample_available = (settings.app_root() / "sample_data" / "exports").is_dir()
    if "use_sample" not in st.session_state:
        st.session_state["use_sample"] = settings.get("USE_SAMPLE_DATA") == "1"
    if st.session_state["use_sample"]:
        st.success("Using the built-in sample data: 3 products (Rice Cooker 1.8L, Electric Kettle 1.7L, "
                   "Air Fryer 4L). Nothing needs to be selected.")
        if st.button("Use my own folders instead"):
            st.session_state["use_sample"] = False
            st.rerun()
    else:
        st.write("Select the two folders below, or try the system first with the built-in sample.")
        if st.button("Use sample data", disabled=not sample_available,
                     help="3 products from the course's legacy system, for people who do not have it"):
            st.session_state["use_sample"] = True
            st.rerun()
    use_sample = st.session_state["use_sample"]
    exports_ok = company_ok = use_sample
    exports_dir = company_dir = ""
    if not use_sample:
        c1, c2 = st.columns([4, 1])
        with c2:
            browse_button("Browse…", "exports")
        with c1:
            exports_dir = st.text_input("Folder with the SAP export files",
                                        value=st.session_state.get("exports_value", settings.get("EXPORTS_DIR") or ""))
        if exports_dir:
            exports_ok, msg = check_exports(exports_dir)
            (st.success if exports_ok else st.error)(msg)
        c1, c2 = st.columns([4, 1])
        with c2:
            browse_button("Browse…", "company")
        with c1:
            company_dir = st.text_input("Folder with the company's Excel files",
                                        value=st.session_state.get("company_value", settings.get("COMPANY_FILES_DIR") or ""))
        if company_dir:
            company_ok, msg = check_company(company_dir)
            (st.success if company_ok else st.error)(msg)

    # A saved key counts only if it has not been rejected since; a new or rejected key must pass Test key
    key_ok = st.session_state.get("key_ok", False) or \
        (bool(current) and not key and not st.session_state.get("key_problem"))
    ready = key_ok and exports_ok and company_ok
    if not key_ok:
        st.caption("Press **Test key** first; Save and start is enabled when the key works.")
    if st.button("Save and start", type="primary", disabled=not ready):
        values = {"LLM_MODEL": model, "LLM_PRICE_INPUT_PER_1M": price_in, "LLM_PRICE_OUTPUT_PER_1M": price_out,
                  "USE_SAMPLE_DATA": "1" if use_sample else "0",
                  "EXPORTS_DIR": exports_dir, "COMPANY_FILES_DIR": company_dir}
        if key:
            values["LLM_API_KEY"] = key
        settings.save(values)
        st.session_state.pop("loaded", None)
        st.session_state.pop("key_problem", None)
        st.session_state["page"] = "Explain a product"
        st.rerun()


# ---------------------------------------------------------------- data pipeline

def load_data(force=False):
    if st.session_state.get("loaded") and not force:
        return True
    exports, company = settings.data_folders()
    with st.status("Reading the legacy system's files…", expanded=False) as status:
        try:
            status.write("Cleaning SAP exports")
            clean_sap_exports.run(exports, CLEAN)
            status.write("Cleaning price lists and old product BOMs")
            clean_company_files.run(company, CLEAN)
            status.write("Comparing this year's costs with last year's")
            compare.compare(CLEAN, COMPARE)
            status.update(label="Data loaded", state="complete")
        except SystemExit as exc:
            status.update(label="Could not read the files", state="error")
            st.error(f"{exc}  \nCheck the folders in Settings.")
            return False
        except Exception as exc:
            status.update(label="Could not read the files", state="error")
            st.error(f"Something in the files could not be read ({type(exc).__name__}: {exc}).")
            return False
    st.session_state["loaded"] = True
    return True


# ---------------------------------------------------------------- explain page

def explain_page():
    st.title("Why did this product's cost change?")
    if not load_data():
        return
    products = pd.read_csv(COMPARE / "compare_products.csv", dtype=str)
    items = pd.read_csv(COMPARE / "compare_items.csv", dtype=str)
    if products.empty:
        st.info("No products found in the exported files.")
        return

    labels = {f"{r.product} {r.product_desc}": r.product for r in products.itertuples()}
    choice = st.selectbox("Product", list(labels))
    product = labels[choice]
    p = products[products["product"] == product].iloc[0]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Material cost FY2025", f"{float(p.old_material_cost):.4f} MYR")
    c2.metric("Material cost now (SAP)", f"{float(p.new_material_cost):.4f} MYR",
              f"{float(p.change_myr):+.4f} MYR ({float(p.change_pct):+.2f}%)", delta_color="inverse")
    c3.metric("Items up / down", f"{p['items_up']} / {p['items_down']}")
    c4.metric("Check", "OK" if p["check"] == "ok" else "See note")
    if p["check"] != "ok":
        st.warning(p["check"])

    st.subheader("Items that changed")
    changed = items[(items["product"] == product) & (items["direction"] != "same")].copy()
    for col in ["contribution_myr", "price_effect_myr", "fx_effect_myr", "old_unit_cost", "new_unit_cost"]:
        changed[col] = changed[col].astype(float)
    changed = changed.sort_values("contribution_myr", key=abs, ascending=False)
    # Biggest contribution at the top; red = made the product dearer, green = cheaper
    import altair as alt
    chart = alt.Chart(changed).mark_bar().encode(
        x=alt.X("contribution_myr:Q", title="Contribution to the change (MYR)"),
        y=alt.Y("component_desc:N", title=None, sort=alt.SortField("abs_contribution", order="descending")),
        color=alt.condition("datum.contribution_myr > 0", alt.value("#c0392b"), alt.value("#1e8449")),
        tooltip=["component", "component_desc", "contribution_myr", "share_of_change_pct"],
    ).transform_calculate(abs_contribution="abs(datum.contribution_myr)").properties(height=28 * len(changed) + 40)
    st.altair_chart(chart, width="stretch")
    st.dataframe(
        changed[["component", "component_desc", "qty", "old_unit_cost", "new_unit_cost", "contribution_myr",
                 "share_of_change_pct", "price_effect_myr", "fx_effect_myr", "old_source", "new_source"]],
        hide_index=True, width="stretch",
        column_config={"component": "Item", "component_desc": "Description", "qty": "Qty",
                       "old_unit_cost": "Unit cost FY2025", "new_unit_cost": "Unit cost now",
                       "contribution_myr": "Contribution (MYR)", "share_of_change_pct": "% of change",
                       "price_effect_myr": "Price effect", "fx_effect_myr": "FX effect",
                       "old_source": "Source FY2025", "new_source": "Source now"})

    st.subheader("Reasons")
    use_ai = st.toggle("Use AI to group and summarise the reasons", value=settings.get("LLM_PROVIDER") != "off")
    if st.button("Explain", type="primary"):
        with st.spinner("Collecting the supplier remarks and checking the answer (up to 30 seconds)…"):
            started = time.time()
            report, path = explain.explain(CLEAN, COMPARE, product, use_ai, ANSWERS)
            seconds = time.time() - started
        st.session_state["report"] = (product, report, seconds, explain.explain.last)

    if st.session_state.get("report") and st.session_state["report"][0] == product:
        _, report, seconds, last = st.session_state["report"]
        reason = last["info"].get("fallback_reason", "")
        if key_problem(reason):
            # SUBMISSION 3.3 rule 5: a bad key does not crash the system; the setup screen opens again
            st.session_state["key_problem"] = reason
            st.session_state["key_ok"] = False
            st.session_state["page"] = "Settings"
            st.rerun()
        elif use_ai and not last["used_ai"]:
            st.warning(f"AI not used: {reason}. The comparison and the raw reasons are shown below.")
        st.caption(f"Answer ready in {seconds:.1f} s"
                   + (f" · {last['info'].get('input_tokens', 0)} + {last['info'].get('output_tokens', 0)} tokens"
                      if last["used_ai"] else ""))
        # The report repeats the header and the table; show from the reasons onwards
        body = report.split("## Reasons given by suppliers (2026)", 1)
        shown = "## Reasons given by suppliers (2026)" + body[1] if len(body) == 2 else report
        # smaller headings inside the page
        shown = re.sub(r"^(#{2,3}) ", lambda m: "#" * (len(m[1]) + 2) + " ", shown, flags=re.M)
        st.markdown(shown)
        st.download_button("Download this answer (Markdown)", report, file_name=f"{product}_price_change.md")


# ---------------------------------------------------------------- data checks page

def checks_page():
    st.title("Data checks")
    st.write("Things found in the files that procurement should know about. Nothing here was changed or "
             "dropped; it is only reported.")
    if not load_data():
        return
    issues = pd.read_csv(CLEAN / "data_issues.csv", dtype=str).fillna("")
    kinds = sorted(issues["issue"].unique())
    pick = st.multiselect("Show", kinds, default=kinds)
    st.dataframe(issues[issues["issue"].isin(pick)], hide_index=True, width="stretch")
    if st.button("Reload the files"):
        load_data(force=True)


# ---------------------------------------------------------------- main

if not settings.is_set_up():
    settings_page(first_run=True)
else:
    pages = ["Explain a product", "Data checks", "Settings"]
    page = st.sidebar.radio("Go to", pages, index=pages.index(st.session_state.get("page", pages[0])))
    st.session_state["page"] = page
    st.sidebar.caption("Reads the SAP export files and the company's Excel files only. "
                       "It never connects to the SAP database.")
    if page == "Explain a product":
        explain_page()
    elif page == "Data checks":
        checks_page()
    else:
        settings_page(first_run=False)
