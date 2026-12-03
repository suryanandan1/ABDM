import streamlit as st

import api

st.space("large")
_, middle, _ = st.columns([1, 1.3, 1])
with middle:
    st.title("ABDM Hospital", anchor=False, icon=":material/local_hospital:", text_alignment="center")
    st.caption("Hospital records, lab work and ABDM health data exchange in one place.", text_alignment="center")
    st.space("small")
    if reason := st.session_state.pop("signed_out_reason", None):
        st.info(reason, icon=":material/schedule:")

    needs_code = st.session_state.get("login_needs_code", False)
    with st.form("login", border=True):
        st.subheader("Sign in", anchor=False)
        username = st.text_input("Username or ABHA address", key="login_username",
                                 placeholder="e.g. dr.sharma or name@abdm", icon=":material/person:")
        password = st.text_input("Password", type="password", key="login_password", icon=":material/lock:")
        # Fixed slot for the code box, so showing it does not move the submit button out of its place in the form
        otp_slot = st.container()
        otp = otp_slot.text_input("6-digit code from your authenticator app", key="login_otp", max_chars=6,
                                  icon=":material/pin:") if needs_code else None
        submitted = st.form_submit_button("Sign in", type="primary", icon=":material/login:", width="stretch")
    st.caption("Staff sign in with their username. Patients sign in with their ABHA address.", text_alignment="center")

    if submitted:
        try:
            result = api.login(username.strip(), password, otp)
        except api.ApiError as exc:
            if exc.code in ("mfa_required", "mfa_invalid"):
                st.session_state.login_needs_code = True
                if exc.code == "mfa_required":
                    st.rerun()
            st.error(str(exc), icon=":material/error:")
        else:
            st.session_state.auth = {"token": result["access_token"], "user": result["user"]}
            st.session_state.login_needs_code = False
            st.rerun()
