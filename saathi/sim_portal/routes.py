"""Self-contained multi-step simulated Income Certificate portal (/sim-portal).

Used for end-to-end testing of DOM navigation, vault key mapping, document
upload, OTP handoff, legal declaration approval, and receipt verification
without touching real government websites.
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter, Form, HTTPException
from fastapi.responses import HTMLResponse

router = APIRouter(prefix="/sim-portal", tags=["sim-portal"])

_BASE_STYLE = """
<style>
  body { font-family: system-ui, -apple-system, sans-serif; background: #f3f6fa; color: #0f172a; margin: 0; padding: 24px; }
  .shell { max-width: 680px; margin: 0 auto; background: #ffffff; border: 1px solid #cbd5e1; border-radius: 10px; overflow: hidden; box-shadow: 0 2px 10px rgba(15,23,42,0.06); }
  .gov-bar { background: #1e3a5f; color: #fff; padding: 14px 20px; display: flex; justify-content: space-between; align-items: center; }
  .gov-bar span { font-size: 12px; opacity: 0.85; background: rgba(255,255,255,0.14); padding: 3px 8px; border-radius: 999px; }
  .content { padding: 22px; }
  .steps { display: flex; gap: 8px; margin-bottom: 18px; font-size: 12px; }
  .step { flex: 1; padding: 6px 10px; border-radius: 6px; background: #f1f5f9; color: #475569; text-align: center; }
  .step.active { background: #dbeafe; color: #1d4ed8; font-weight: 600; }
  .field { margin-bottom: 14px; }
  label { display: block; font-size: 13px; font-weight: 600; margin-bottom: 5px; color: #334155; }
  input[type=text], input[type=date], input[type=number], input[type=tel], input[type=email], select {
    width: 100%; box-sizing: border-box; padding: 9px 11px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 14px;
  }
  input[type=file] { font-size: 13px; }
  .row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .btn { background: #1d4ed8; color: #fff; border: none; padding: 10px 18px; border-radius: 6px; font-size: 14px; font-weight: 600; cursor: pointer; text-decoration: none; display: inline-block; }
  .btn-submit { background: #15803d; }
  .check { display: flex; align-items: flex-start; gap: 8px; background: #fefce8; border: 1px solid #fde047; padding: 12px; border-radius: 6px; margin: 14px 0; font-size: 13px; }
  .receipt { background: #ecfdf5; border: 1px solid #6ee7b7; padding: 18px; border-radius: 8px; }
</style>
"""


def _page(title: str, active_step: int, body: str) -> HTMLResponse:
    steps = ["1. Applicant", "2. Income & Docs", "3. Verify & Submit", "4. Receipt"]
    step_html = "".join(
        f'<div class="step {"active" if idx + 1 == active_step else ""}">{label}</div>'
        for idx, label in enumerate(steps)
    )
    html = f"""<!doctype html>
<html>
<head><meta charset="utf-8"><title>{title}</title>{_BASE_STYLE}</head>
<body>
  <div class="shell">
    <div class="gov-bar">
      <strong>State e-District Portal · Income Certificate</strong>
      <span>SIMULATED PORTAL</span>
    </div>
    <div class="content">
      <div class="steps">{step_html}</div>
      {body}
    </div>
  </div>
</body>
</html>"""
    return HTMLResponse(html)


@router.get("", response_class=HTMLResponse)
async def portal_home() -> HTMLResponse:
    return _page(
        "e-District · Income Certificate",
        1,
        """
        <h2>Application for Income Certificate</h2>
        <p style="font-size:14px;color:#475569;">This simulated portal mirrors a multi-stage government service for safe local testing.</p>
        <ul style="font-size:13px;color:#334155;line-height:1.7;">
          <li>Identity &amp; residential details</li>
          <li>Annual family income &amp; document uploads</li>
          <li>OTP verification &amp; legal declaration</li>
        </ul>
        <a class="btn" href="/sim-portal/step1">Start Application</a>
        """,
    )


@router.get("/step1", response_class=HTMLResponse)
async def step1_form() -> HTMLResponse:
    return _page(
        "Step 1 · Applicant Details",
        1,
        """
        <h3>Step 1: Applicant &amp; Address Details</h3>
        <form action="/sim-portal/step2" method="get">
          <div class="row">
            <div class="field">
              <label for="full_name">Applicant Full Name</label>
              <input id="full_name" name="full_name" type="text" required />
            </div>
            <div class="field">
              <label for="father_or_husband_name">Father / Husband Name</label>
              <input id="father_or_husband_name" name="father_or_husband_name" type="text" required />
            </div>
          </div>
          <div class="row">
            <div class="field">
              <label for="date_of_birth">Date of Birth</label>
              <input id="date_of_birth" name="date_of_birth" type="date" required />
            </div>
            <div class="field">
              <label for="mobile_number">Mobile Number</label>
              <input id="mobile_number" name="mobile_number" type="tel" required />
            </div>
          </div>
          <div class="field">
            <label for="address_line">Residential Address</label>
            <input id="address_line" name="address_line" type="text" required />
          </div>
          <div class="row">
            <div class="field">
              <label for="district">District</label>
              <input id="district" name="district" type="text" required />
            </div>
            <div class="field">
              <label for="pincode">PIN Code</label>
              <input id="pincode" name="pincode" type="text" required />
            </div>
          </div>
          <div class="field">
            <label for="purpose">Purpose of Income Certificate</label>
            <input id="purpose" name="purpose" type="text" placeholder="e.g. Scholarship / Fee Concession" required />
          </div>
          <button class="btn" type="submit">Continue to Income &amp; Documents</button>
        </form>
        """,
    )


@router.get("/step2", response_class=HTMLResponse)
async def step2_form(full_name: str = "Applicant") -> HTMLResponse:
    return _page(
        "Step 2 · Income & Documents",
        2,
        f"""
        <h3>Step 2: Income &amp; Supporting Documents ({escape(full_name)})</h3>
        <form action="/sim-portal/step3" method="get">
          <div class="row">
            <div class="field">
              <label for="occupation">Occupation</label>
              <select id="occupation" name="occupation">
                <option value="">-- Select Occupation --</option>
                <option value="Salaried">Salaried</option>
                <option value="Self-Employed">Self-Employed</option>
                <option value="Agriculture">Agriculture</option>
                <option value="Student">Student</option>
              </select>
            </div>
            <div class="field">
              <label for="annual_family_income">Annual Family Income (INR)</label>
              <input id="annual_family_income" name="annual_family_income" type="number" required />
            </div>
          </div>
          <div class="field">
            <label for="aadhaar_card">Upload Aadhaar Card (aadhaar_card)</label>
            <input id="aadhaar_card" name="aadhaar_card" type="file" required />
          </div>
          <div class="field">
            <label for="income_proof">Upload Income Proof (income_proof)</label>
            <input id="income_proof" name="income_proof" type="file" required />
          </div>
          <button class="btn" type="submit">Continue to application review</button>
        </form>
        """,
    )


@router.get("/step3", response_class=HTMLResponse)
async def step3_form(
    occupation: str = "", annual_family_income: str = "", aadhaar_card: str = "", income_proof: str = "",
) -> HTMLResponse:
    return _page(
        "Step 3 · Application review",
        3,
        f"""
        <h2>Application review</h2>
        <dl>
          <dt>Occupation</dt><dd>{escape(occupation) or '—'}</dd>
          <dt>Annual family income (INR)</dt><dd>{escape(annual_family_income) or '—'}</dd>
          <dt>Aadhaar document</dt><dd>{escape(aadhaar_card) or '—'}</dd>
          <dt>Income proof</dt><dd>{escape(income_proof) or '—'}</dd>
        </dl>
        <h3>OTP verification and legal declaration</h3>
        <form action="/sim-portal/receipt" method="post">
          <div class="field">
            <label for="otp_code">Enter 6-digit Mobile OTP (Demo OTP: 482910)</label>
            <input id="otp_code" name="otp_code" type="text" inputmode="numeric" pattern="482910" maxlength="6"
                   title="Enter the six-digit demo OTP shown above" placeholder="Enter OTP sent to registered mobile" required />
          </div>
          <label class="check">
            <input id="declaration" name="declaration" type="checkbox" required />
            <span>I hereby declare that all income and personal details provided are true to the best of my knowledge.</span>
          </label>
          <button class="btn btn-submit" type="submit">Submit Application</button>
        </form>
        """,
    )


@router.post("/receipt", response_class=HTMLResponse)
async def receipt_page(otp_code: str = Form(default=""), declaration: str = Form(default="")) -> HTMLResponse:
    if otp_code != "482910" or declaration != "on":
        raise HTTPException(status_code=422, detail="Verify the demo code and accept the declaration before submitting.")
    return _page(
        "Step 4 · Acknowledgement Receipt",
        4,
        """
        <div class="receipt">
          <h3 style="margin-top:0;color:#065f46;">Application Submitted Successfully</h3>
          <p><strong>Application Reference No:</strong> <code>SAATHI-INC-2026-84721</code></p>
          <p><strong>Service:</strong> Income Certificate (Simulated e-District)</p>
          <p><strong>OTP Status:</strong> Verified</p>
        </div>
        """,
    )
