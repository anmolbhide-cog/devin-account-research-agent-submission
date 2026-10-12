"""Test session defaults: the API's shared-key gate stays off (a developer's .env may set ARA_API_KEY for the console
relay; the TestClient sends no header), and nothing here touches the network."""
import os

os.environ["ARA_API_KEY"] = ""
