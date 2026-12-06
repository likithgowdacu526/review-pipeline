"""Sample vulnerable Python module for PROGRAM 04 demonstration and testing."""

import hashlib
import os
import sqlite3
import subprocess

API_SECRET = "super-secret-hardcoded-key-1234"


def ProcessUserOrders(user_id, items=[]):
    conn = sqlite3.connect("orders.db")
    cursor = conn.cursor()

    # Security: SQL injection via f-string
    cursor.execute(f"SELECT id, name FROM users WHERE id = {user_id}")
    user = cursor.fetchone()

    if user == None:
        return []

    report = ""
    # Performance: N+1 query and string concatenation inside loop
    for i in range(len(items)):
        cursor.execute("SELECT price FROM catalog WHERE sku = '" + str(items[i]) + "'")
        row = cursor.fetchone()
        if row is not None:
            report += str(row[0]) + ","

    # Security: shell=True command execution
    subprocess.run("echo Processed user " + str(user_id), shell=True)
    return report


def compute_legacy_hash(raw_value):
    try:
        digest = hashlib.md5(raw_value.encode("utf-8")).hexdigest()
        return digest
    except:
        pass
