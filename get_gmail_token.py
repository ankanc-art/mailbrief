#!/usr/bin/env python3
"""
Run this ONCE on your local machine to generate the Gmail OAuth token.
It will print a JSON string that you paste into GitHub Secrets as GMAIL_TOKEN_JSON.

Prerequisites:
  pip install google-auth-oauthlib google-auth-httplib2 google-api-python-client

Steps:
  1. Go to https://console.cloud.google.com/
  2. Create a project (or use existing)
  3. Enable the Gmail API
  4. Go to APIs & Services > Credentials > Create Credentials > OAuth 2.0 Client ID
  5. Application type: Desktop app
  6. Download the JSON — save it as credentials.json in this folder
  7. Run: python get_gmail_token.py
  8. A browser window opens — log in with your Gmail account (ankan.c@gmail.com)
  9. Copy the printed JSON and add it as GitHub secret GMAIL_TOKEN_JSON
"""

import json
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
import pickle, os

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

def main():
    if not os.path.exists("credentials.json"):
        print("ERROR: credentials.json not found.")
        print("Download it from Google Cloud Console > APIs & Services > Credentials")
        return

    flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
    creds = flow.run_local_server(port=0)

    token_data = {
        "token":         creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri":     creds.token_uri,
        "client_id":     creds.client_id,
        "client_secret": creds.client_secret,
        "scopes":        list(creds.scopes),
    }

    json_str = json.dumps(token_data, indent=2)

    print("\n" + "="*60)
    print("SUCCESS — copy everything between the lines into GitHub Secret GMAIL_TOKEN_JSON:")
    print("="*60)
    print(json_str)
    print("="*60 + "\n")

    # Also save locally for testing
    with open("gmail_token.json", "w") as f:
        f.write(json_str)
    print("Also saved to gmail_token.json for local testing.")
    print("\nIMPORTANT: Do NOT commit gmail_token.json to GitHub.")

if __name__ == "__main__":
    main()
