import streamlit as st

from ui import LAB_ORDER, fmt_datetime, open_link, paged_table, patient_label, status_label

TABS = {"Awaiting sample": "ordered", "Results to enter": "sample_collected,in_progress", "Completed": "completed", "All": ""}
tab = st.segmented_control("Worklist", list(TABS), default="Awaiting sample", key="lab_tab") or "Awaiting sample"
items = paged_table(
    "/lab/orders", "lab_page", alt="Lab orders", caption="{total} order(s)", status=TABS[tab],
    row=lambda o: {"#": o["id"], "Ordered": fmt_datetime(o["created_at"]), "Patient": patient_label(o["patient"]),
                   "Test": o["test"]["name"], "Priority": o["priority"].upper(), "Doctor": o["doctor"]["full_name"],
                   "Status": status_label(o["status"]),
                   "Report": status_label(o["report"]["status"]) if o.get("report") else "—"})
open_link("Open order", items, "lab_open", lambda o: f"#{o['id']} · {o['test']['name']} · {o['patient']['full_name']}",
          LAB_ORDER)
