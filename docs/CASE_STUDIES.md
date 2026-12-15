# Applied work in business intelligence and digital technology

[Portfolio](MAINTAINER.md) · [Research](RESEARCH.md) · [ORCID](https://orcid.org/0009-0008-9577-2906)

These summaries connect my business intelligence and digital technology
work to concrete contributions: SQL and Power BI reporting at Curo, and
website and staff-portal development for Shubh Lam. They explain the
engineering decisions without including customer records, employee records
or internal source code.

## Shubh Lam: B2B catalogue and staff workflows

**Role:** voluntary website and portal development, 2026.

The project combines a public B2B catalogue with staff workflows for recording
sales visits and following up with customers. The public site and the staff
portal serve different audiences and access requirements.

My contribution includes:

- Translating business requirements into catalogue navigation and enquiry flows.
- Developing visit records, follow-up workflows and reporting filters.
- Supporting location capture and separate staff and administrator access.
- Testing workflows and refining behaviour through user feedback.

The engineering focus is on making everyday work easy to record and retrieve,
with access controls suited to each user's role. Development combines
AI-assisted implementation with workflow design, testing and iteration.

**Explore:** [public website](https://shubhlam.com/) ·
[role recorded on ORCID](https://orcid.org/0009-0008-9577-2906).

The public website demonstrates the catalogue. Staff workflows require
authorised access; the link is not a public portal demonstration. This
repository does not distribute Shubh Lam's application source.

## Curo Group: business intelligence and data quality

**Role:** Business Intelligence & Data Insights Analyst, 2025–present.

My work connects operational questions to SQL logic, Power BI models and
reports that stakeholders can examine and use. It spans governance, HR and
operations, with an emphasis on definitions, reconciliation and traceability.

| Work area | My contribution | Engineering focus |
| --- | --- | --- |
| Central Action Tracker | Views of action owners, deadlines, status and ageing, with summary-to-detail navigation and stakeholder-led refinements | Consistent status definitions, date logic and usable filters |
| Risk and governance reporting | Risk-calculation validation, reconciliation of reporting methods and explanations supporting committee reporting | Traceable calculations and agreement between source data and reported measures |
| Data protection reporting | Reporting on subject access requests and data incidents | Workflow states, deadline logic, distinct counts and data-quality checks |
| People and training analytics | People First API investigation, department mappings, training reporting and technical documentation | Join keys, missing records, integration coverage and clear data requirements |

**Tools:** SQL/T-SQL, Python, Power BI, DAX, Power Query and REST/OData APIs.

These are personal contribution summaries. Employer systems and datasets
remain internal; they are not presented as independently reproducible public
projects. [Employment and background](https://orcid.org/0009-0008-9577-2906).

## AWS Reliability Lab

A healthy response can hide a loss of redundancy. In a two-node local
exercise, all 12 requests still succeeded when one backend stopped serving
traffic. When both nodes were unavailable the router returned HTTP 503.
Restoring them produced six responses from each.

This guided, AI-assisted project combines an EC2 Auto Scaling web tier,
a Python Lambda and DynamoDB API, and CloudWatch alarms with SNS notifications.
The CloudFormation template passed static validation for London. All 23 local
tests passed, using synthetic data and mocked AWS services. Live deployment
and email delivery remain unverified.

[Explore the lab](portfolio/aws-reliability-lab/README.md) ·
[Inspect the tests](portfolio/aws-reliability-lab/test-results.txt) ·
[Review the infrastructure](portfolio/aws-reliability-lab/lab.yaml)

## Car Sales Lakehouse

The four sales in a new delivery all predated the latest recorded sale.
A date filter would have skipped the entire update. This guided data
engineering project tracks the arrival of each file separately from its
transaction dates.

The local PySpark and Delta Lake run accepted 1,852 of 1,853 records.
It held one impossible date for review and retained 31 sales with missing
dealer names. Replaying the update added zero duplicates. All 12 pipeline
checks passed, including reconciliation against the reporting model.

[See the project and sample results](portfolio/car-sales-lakehouse/README.md) ·
[Open the notebook](portfolio/car-sales-lakehouse/Car_Sales_Lakehouse.ipynb) ·
[Inspect the tests](portfolio/car-sales-lakehouse/examples/validation.json)

This AI-assisted example uses [Ansh Lamba’s tutorial](https://www.youtube.com/watch?v=6_hXeNg9TJ0)
and sample data. Its Azure configuration is provided as an undeployed template.

## How these projects connect

The common thread is turning ambiguous requirements into explicit data and
behavioural rules: define the input, check the transformation, make exceptions
visible and document the result. [Agent Anvil](../README.md) offers a public,
runnable example of that approach in AI-agent regression testing.
