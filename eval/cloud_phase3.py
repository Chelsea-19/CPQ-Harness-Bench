"""Public Google Cloud transport for the frozen Gemini protocol, using local ADC."""
import os
import re
import runpy
import sys
from agents.gemini import Gemini, MODEL, URL


class CloudSession:
    def __init__(self,project):
        import google.auth
        from google.auth.transport.requests import AuthorizedSession
        credentials,_ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        self.session=AuthorizedSession(credentials)
        if not re.fullmatch("[a-z][a-z0-9-]{4,28}[a-z0-9]",project):
            raise ValueError("Expected project ID")
        self.target=f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/publishers/google/models/{MODEL}:generateContent"

    def post(self,url,*,json,timeout,**kwargs):
        if url != URL:
            raise ValueError("Unexpected service")
        return self.session.post(self.target,json=json,timeout=timeout,allow_redirects=False)


def main():
    project=os.environ["GOOGLE_CLOUD_PROJECT"]
    original=Gemini.__init__
    def setup(self,*args):
        original(self,*args)
        self.session.close()
        self.session=CloudSession(project)
    Gemini.__init__=setup
    os.environ.setdefault("GEMINI_API_KEY","unused-cloud-transport")
    if sys.argv[2:]==["replicate"]:
        from eval.replicate3 import run
        run(int(sys.argv[1]))
    else:
        runpy.run_module("eval.phase3",run_name="__main__")


if __name__=="__main__":
    main()

