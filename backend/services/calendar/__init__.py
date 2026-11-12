"""Appointment booking with Google Calendar and Microsoft 365 (issue #39).

apps: the server's own OAuth apps (super admins, Settings → Calendar apps). connections: an organisation's connected
calendars, their sign-in and tokens. providers: the Google Calendar and Microsoft Graph calls, plain httpx. settings:
appointment types, bookable hours and rules. slots: free times, pure. booking: find, book, move and cancel on calls.
"""
