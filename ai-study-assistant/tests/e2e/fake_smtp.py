"""A mail server that prints every message as one line of JSON (standard library only)."""
import email
import email.policy
import json
import socketserver


