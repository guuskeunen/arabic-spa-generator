<!-- markdownlint-disable MD013 MD033 MD041 -->
<p align="center">
  <img src="docs/assets/hero.png" alt="Arabic SPA Generator: bilingual Sales & Purchase Agreements, generated from your CRM, with Arabic that is actually readable" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.11-d4a853?labelColor=0b3d36&logo=python&logoColor=f5efe3" alt="Python 3.11">
  <img src="https://img.shields.io/badge/FastAPI-async%20API-d4a853?labelColor=0b3d36&logo=fastapi&logoColor=f5efe3" alt="FastAPI">
  <img src="https://img.shields.io/badge/AWS-Lambda%20·%20SQS%20·%20S3-d4a853?labelColor=0b3d36" alt="AWS Lambda, SQS and S3">
  <img src="https://img.shields.io/badge/Salesforce-ready-d4a853?labelColor=0b3d36" alt="Salesforce-ready">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-d4a853?labelColor=0b3d36" alt="MIT license"></a>
</p>

<p align="center">
  <a href="examples/pdfs/sample-spa-filled.pdf"><b>Example agreement (PDF)</b></a> ·
  <a href="#why-not-just-ask-chatgpt-or-claude"><b>Why not ChatGPT?</b></a> ·
  <a href="#connects-with-salesforce-and-any-other-crm"><b>Salesforce</b></a> ·
  <a href="#quick-start"><b>Quick start</b></a>
</p>

<p align="center">
  <img src="docs/assets/fill.gif" alt="Animation: one POST /generate-spa call fills a bilingual agreement row by row, English on the left and Arabic on the right" width="620">
</p>

A property sale in the UAE or Bahrain is signed on a **Sales & Purchase Agreement (SPA)** in
English and Arabic. The deal data already lives in the CRM, yet the agreement is often still
typed by hand into a Word or PDF template. Slow, and a typo in a price or a passport number is
a typo in a legal document.

**Arabic SPA Generator fills your own approved template with the deal data in one API call**
and sends the finished PDF back to the CRM.

## The hard part: Arabic in a PDF

Arabic letters change shape depending on their neighbours, and the text runs right to left.
Most PDF libraries handle neither, so automated contracts come out like the left side below.

<p align="center">
  <img src="docs/assets/before-after.png" alt="Left: Arabic from a typical PDF library, with disconnected letters in reverse order. Right: the same fields from Arabic SPA Generator, joined and right to left" width="100%">
</p>

## What you get

<table>
  <tr>
    <td width="33%" valign="top">
      <h3>📄 Your template, untouched</h3>
      Upload the PDF your legal team approved. Values land at exact positions; nothing about
      the layout is regenerated.
    </td>
    <td width="33%" valign="top">
      <h3>🔤 Arabic done right</h3>
      Letters joined into their proper forms, right to left and right-aligned, set in Amiri.
      English and Arabic side by side.
    </td>
    <td width="33%" valign="top">
      <h3>📏 Fits the box</h3>
      Word wrap on real font metrics, vertical alignment, and truncation with a warning, so a
      long name never runs over a signature line.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h3>🔗 Built for CRMs</h3>
      Async API with a callback: the CRM asks for an agreement and gets the download link back
      on the record.
    </td>
    <td valign="top">
      <h3>🏢 Multi-tenant</h3>
      Every customer org has its own templates, files and API keys, scoped per environment and
      per endpoint.
    </td>
    <td valign="top">
      <h3>🔒 Secure by default</h3>
      Uploads checked by file signature and quarantined when they fail, HTTPS-only callbacks,
      download links that expire.
    </td>
  </tr>
</table>

## Example PDFs

A two-page agreement (parties, property, price, payment plan, terms and signatures), filled
through the same code the API runs.

<p align="center">
  <a href="examples/pdfs/sample-spa-filled.pdf"><img src="docs/assets/spa-after-p1.png" alt="Page 1 of the filled agreement: parties, property and price" width="45%"></a>
  &nbsp;
  <a href="examples/pdfs/sample-spa-filled.pdf"><img src="docs/assets/spa-after-p2.png" alt="Page 2: payment plan, terms and signatures" width="45%"></a>
</p>

| File | What it is |
| --- | --- |
| [sample-spa-template.pdf](examples/pdfs/sample-spa-template.pdf) | The blank bilingual template, as an agency would upload it |
| [sample-spa-request.json](examples/pdfs/sample-spa-request.json) | The `POST /generate-spa` body that fills it: 44 text fields |
| [sample-spa-filled.pdf](examples/pdfs/sample-spa-filled.pdf) | The result |
| [sample-spa-unshaped.pdf](examples/pdfs/sample-spa-unshaped.pdf) | The same request with Arabic shaping switched off, for comparison |

All names, ID numbers, the property and the terms are fictional.

## Why not just ask ChatGPT or Claude?

For a draft, you can: a chat assistant writes Arabic well and will happily produce a contract.
An SPA is not a draft, though.

- **A contract must not be rewritten.** The wording of an SPA is approved by lawyers. A
  language model generates text; even when asked to only fill in blanks it can rephrase a
  clause, round a price or swap a date format. This service has no model in it at all: the
  wording and layout stay exactly what legal approved, and the values are exactly what is in
  the CRM.
- **The PDF is the hard part.** When a chat assistant makes a PDF, it writes code with a
  standard PDF library, and libraries like ReportLab do not shape Arabic out of the box. The
  result is often the broken text shown above.
- **The data is already in Salesforce.** Pasting a buyer's name, passport number and price
  into a chat for every deal is slow, error-prone and sends client personal data to a
  third-party tool. Here the CRM calls the API directly; nothing is copied by hand.
- **It has to be repeatable and auditable.** The hundredth agreement comes out the same as the
  first, every generated file is stored per customer, download links expire, and access is
  controlled per key.

AI still has a place around it, for example to draft the clause library or translate a new
template once. The generation itself should be boring and exact.

## Connects with Salesforce (and any other CRM)

```mermaid
sequenceDiagram
    autonumber
    participant SF as Salesforce Opportunity
    participant API as Arabic SPA Generator
    participant S3 as Storage
    SF->>API: POST /generate-spa (org ID, template, deal fields)
    API-->>SF: queued, job_id
    API->>S3: render the agreement, store the PDF
    API->>SF: callback with a download link
    Note over SF: link saved on the Opportunity
```

- `customer_id` is the Salesforce org ID (15 or 18 characters, normalised to 18), so each org
  only sees its own templates and agreements.
- `options.opportunity_id` ties a generated agreement to the deal it belongs to.
- `options.callback_url` receives the result, so an Apex callout or a Flow can write the
  download link back to the Opportunity.
- Templates can be grouped per sales team with a `segment_tag`.

The Salesforce package itself (button, Apex callout, callback handler) is not part of this
repository. Anything that can make an HTTPS request and receive a webhook can use the API the
same way: HubSpot, Zoho, Dynamics, n8n or a back-office script.

## How it is built

```mermaid
flowchart LR
    CRM[Salesforce / CRM] -->|POST /generate-spa<br>x-api-key| APIGW[API Gateway]
    APIGW --> SUB[Submitter Lambda<br>auth + validation]
    SUB -->|key policies| DDB[(DynamoDB)]
    SUB -->|job| SQS[[SQS queue]]
    SQS --> WRK[Worker Lambda<br>PyMuPDF render]
    WRK -->|template in, PDF out| S3[(S3)]
    WRK -->|callback: presigned link| CRM
    classDef aws fill:#0b3d36,stroke:#d4a853,color:#f5efe3
    classDef ext fill:#d4a853,stroke:#0b3d36,color:#0b3d36
    class APIGW,SUB,DDB,SQS,WRK,S3 aws
    class CRM ext
```

- **Python, FastAPI, PyMuPDF**, with `arabic-reshaper` and `python-bidi` for shaping and
  direction ([app/utils/pdf_helpers.py](app/utils/pdf_helpers.py)).
- **AWS Lambda** container images behind API Gateway. Rendering runs async through SQS,
  because API Gateway cuts requests off at about 29 seconds.
- **Security**: per-key policies in DynamoDB bound to an environment, customer orgs and
  endpoints; callback URLs restricted to public HTTPS hosts; uploaded templates checked by file
  signature before they are accepted, and quarantined when they fail.
- **Release flow**: dev, staging and prod stages; an image is promoted to prod only after it
  ran in dev, with a disaster recovery runbook.

Details: [architecture](docs/ARCHITECTURE.md) · [API reference](docs/API_REFERENCE.md) ·
[API key operations](docs/OPERATIONS_API_KEYS.md) · [monitoring](docs/OPERATIONS_MONITORING.md) ·
[releases](docs/RELEASE_PROCEDURE.md) · [disaster recovery](docs/DISASTER_RECOVERY.md)

## Quick start

Requirements: Python 3.11 with [Poetry](https://python-poetry.org/).

```sh
poetry install --no-root

# Render the example agreement, no AWS needed
poetry run python scripts/demo_before_after.py   # writes tmp/arabic-demo/

# Run the API locally (needs a .env, see the API reference)
./scripts/run.sh                                 # http://127.0.0.1:8000/docs
```

A request places text items on a template:

```json
{
  "customer_id": "00D000000000000EAA",
  "template_id": "<id returned by POST /templates>",
  "texts": [
    {
      "content": "ليلى ناصر",
      "language": "ar",
      "position": { "page": 1, "x": 312, "y": 266, "width": 233, "height": 40 },
      "style": { "font_family": "Amiri", "font_size": 14 }
    }
  ],
  "options": { "callback_url": "https://example.my.salesforce.com/services/apexrest/spa" }
}
```

The full request format, template upload flow and configuration are in the
[API reference](docs/API_REFERENCE.md). The images in this README come from
`scripts/make_readme_media.py` (needs ffmpeg).

## License

MIT. See [LICENSE](LICENSE). The bundled fonts keep their own licenses.
