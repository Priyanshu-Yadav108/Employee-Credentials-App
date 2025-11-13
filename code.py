# app.py
import streamlit as st
from pymongo import MongoClient
import bcrypt
import base64
from datetime import datetime
import pandas as pd

st.set_page_config(page_title="Employee Credentials Portal", layout="wide")

# -------------------------
# Helpers / DB
# -------------------------
@st.cache_resource
def get_db():
    uri = st.secrets.get("MONGODB_URI")
    if not uri:
        st.error("Missing MongoDB URI in Streamlit secrets. See .streamlit/secrets.toml.example")
        st.stop()
    client = MongoClient(uri)
    # If your URI includes a database name, get_default_database() returns it.
    return client.get_default_database()

db = get_db()
employees_col = db.get_collection("employees")
docs_col = db.get_collection("documents")
doctypes_col = db.get_collection("doc_types")

def hash_password(plain_password: str) -> bytes:
    return bcrypt.hashpw(plain_password.encode(), bcrypt.gensalt())

def check_password(plain_password: str, hashed) -> bool:
    try:
        # hashed may be stored as bytes or Binary or str
        if isinstance(hashed, str):
            hashed = hashed.encode()
        return bcrypt.checkpw(plain_password.encode(), hashed)
    except Exception:
        return False

# -------------------------
# UI
# -------------------------
st.title("Employee Credentials Portal")

menu = st.sidebar.selectbox("Login as", ["Employee", "Admin"])

# ---------- ADMIN ----------
if menu == "Admin":
    st.header("Admin Login")
    admin_user = st.text_input("Admin username")
    admin_pass = st.text_input("Admin password", type="password")

    if st.button("Login as Admin"):
        expected_user = st.secrets.get("ADMIN_USERNAME")
        expected_pass = st.secrets.get("ADMIN_PASSWORD")
        if expected_user is None or expected_pass is None:
            st.error("Admin credentials not set in secrets. Add ADMIN_USERNAME and ADMIN_PASSWORD to .streamlit/secrets.toml")
        elif admin_user == expected_user and admin_pass == expected_pass:
            st.success("Admin authenticated")
            # Admin actions
            st.subheader("Create new employee")
            with st.form("create_employee"):
                new_username = st.text_input("Employee username")
                new_password = st.text_input("Employee password", type="password")
                display_name = st.text_input("Display name (optional)")
                submit_new = st.form_submit_button("Create Employee")
                if submit_new:
                    if not new_username or not new_password:
                        st.warning("Username and password required")
                    else:
                        if employees_col.find_one({"username": new_username}):
                            st.warning("Employee username already exists")
                        else:
                            hashed = hash_password(new_password)
                            employees_col.insert_one({
                                "username": new_username,
                                "password": hashed,
                                "display_name": display_name or new_username,
                                "created_at": datetime.utcnow(),
                            })
                            st.success(f"Employee '{new_username}' created")

            st.subheader("Document types")
            with st.form("add_doctype"):
                dt_name = st.text_input("Document type name (eg: ID, Resume, Contract)")
                dt_desc = st.text_input("Optional description")
                submit_dt = st.form_submit_button("Add type")
                if submit_dt:
                    if not dt_name:
                        st.warning("Type name required")
                    else:
                        if doctypes_col.find_one({"name": dt_name}):
                            st.warning("Document type already exists")
                        else:
                            doctypes_col.insert_one({"name": dt_name, "description": dt_desc})
                            st.success(f"Document type '{dt_name}' added")

            st.write("Existing document types:")
            for d in doctypes_col.find():
                st.write(f"- {d.get('name')}: {d.get('description','')}")

            st.subheader("Import sample CSV / Download dataset")
            col1, col2 = st.columns(2)
            with col1:
                uploaded = st.file_uploader("Upload employees CSV to import (optional)", type=["csv"])
                if st.button("Import CSV"):
                    if uploaded is None:
                        st.warning("Please upload a CSV file first")
                    else:
                        df = pd.read_csv(uploaded)
                        added = 0
                        # Expect columns: username,password,display_name
                        for _, row in df.iterrows():
                            username = str(row.get('username','')).strip()
                            password = str(row.get('password','')).strip()
                            display_name = row.get('display_name', username)
                            if username and password and not employees_col.find_one({"username": username}):
                                employees_col.insert_one({
                                    "username": username,
                                    "password": hash_password(password),
                                    "display_name": display_name,
                                    "created_at": datetime.utcnow(),
                                })
                                added += 1
                        st.success(f"Imported {added} employees")
            with col2:
                if st.button("Download current employees as CSV"):
                    rows = list(employees_col.find({}, {"_id":0, "username":1, "display_name":1}))
                    df = pd.DataFrame(rows)
                    csv = df.to_csv(index=False)
                    st.download_button("Download CSV", data=csv, file_name="employees_export.csv", mime="text/csv")

        else:
            st.error("Invalid admin credentials")

# ---------- EMPLOYEE ----------
elif menu == "Employee":
    st.header("Employee Login")
    username = st.text_input("Username")
    password = st.text_input("Password", type="password")

    if st.button("Login"):
        user_doc = employees_col.find_one({"username": username})
        if not user_doc:
            st.error("No such user")
        else:
            hashed = user_doc.get('password')
            if check_password(password, hashed):
                st.success("Logged in")
                st.subheader(f"Welcome, {user_doc.get('display_name', username)}")

                st.markdown("**Your documents**")
                user_docs = list(docs_col.find({"username": username}))
                if not user_docs:
                    st.info("No documents found. Use the form below to upload.")
                else:
                    for doc in user_docs:
                        st.write(f"**{doc.get('doc_name')}**  (type: {doc.get('doc_type')}) — last updated: {doc.get('updated_at')}")
                        # Provide a download button if a file exists
                        if doc.get('file_name') and doc.get('file_b64'):
                            # unique key for button: include username + doc_name
                            key = f"download_{username}_{doc.get('doc_name')}"
                            b64 = doc.get('file_b64')
                            file_bytes = base64.b64decode(b64)
                            st.download_button(f"Download {doc.get('file_name')}", data=file_bytes, file_name=doc.get('file_name'), key=key)

                st.markdown("---")
                st.subheader("Upload / Update a document")
                with st.form("upload_doc"):
                    doc_name = st.text_input("Document name")
                    # doc types list or fallback to "Other"
                    types_list = [d.get('name') for d in doctypes_col.find()] or ["Other"]
                    doc_type = st.selectbox("Document type", types_list)
                    uploaded_file = st.file_uploader("Choose file")
                    submit_doc = st.form_submit_button("Upload / Update")
                    if submit_doc:
                        if not doc_name or not uploaded_file:
                            st.warning("Provide a document name and file")
                        else:
                            raw = uploaded_file.read()
                            b64 = base64.b64encode(raw).decode()
                            existing = docs_col.find_one({"username": username, "doc_name": doc_name})
                            payload = {
                                "username": username,
                                "doc_name": doc_name,
                                "doc_type": doc_type,
                                "file_name": uploaded_file.name,
                                "file_b64": b64,
                                "content_type": uploaded_file.type,
                                "updated_at": datetime.utcnow(),
                            }
                            if existing:
                                docs_col.update_one({"_id": existing.get('_id')}, {"$set": payload})
                                st.success("Document successfully updated")
                            else:
                                docs_col.insert_one(payload)
                                st.success("Document successfully uploaded")
            else:
                st.error("Incorrect password")

# Sidebar note
st.sidebar.markdown("---")
st.sidebar.info("Files are stored as base64 blobs in MongoDB for this demo. For production, use object storage and store references.")
