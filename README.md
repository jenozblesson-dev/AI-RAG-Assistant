# AI RAG Assistant

**A private AI assistant for an investment company. Staff ask a question in plain English, and get an answer from the company's own documents, with its source.**

Part of [my portfolio](https://jenozblesson-dev.github.io/#assistant) of AML and AI projects.

![The home page, with one question box and suggested questions](screenshots/home-page.png)

> This is a personal project. The company, Fernhaven Wealth, and its staff and documents are made up. The assistant makes mistakes, so check the source. It is not financial or legal advice.

## The problem

A pensions and investments company keeps its rules in many Word, PDF, Excel and PowerPoint files. To answer one question, a person must know which file to open, find the right page, and notice if the file is out of date.

The assistant does that search. It gives a short answer, and shows where it comes from.

## What it does

- **Answers from the company's documents,** and shows the document, version and date.
- **Respects access.** It leaves out every document that the person's team can't open, before it searches.
- **Works out yearly charges.** The program does the sum, not the AI model.
- **Says when it can't find something.** It is made not to guess.
- **Helps with general tasks,** such as a short email. These answers have a label, because they don't come from the documents.

<img src="how-an-answer-is-made.png" width="560" alt="Flow chart: choose between company and general, check access, search in two ways, write the answer with Gemma 4, and show it with its sources">

This way of working is called RAG, retrieval-augmented generation: first search the documents, then let the AI model write the answer from what was found.

## See it work

**An answer, with the lines it comes from**

![An answer about withdrawals, with the lines from the Withdrawals procedure beside it](screenshots/answer-with-source.png)

**A yearly charge, with each step of the sum**

![The yearly charge on 300,000 pounds, worked out from the table of charges](screenshots/answer-with-calculation.png)

## Results

Tested once on 21 hidden questions, marked by an AI. It got 13 right, so it did not reach its target of 19. The program was improved after that, but it has not had a new hidden test. On the 43 practice questions, the improved version got 34 right by the app's own check.

## Limitations

- **It can be wrong or leave something out.** Always open the source.
- **It can choose the wrong side.** A general task about clients is sometimes answered from the company documents.
- **It uses a small AI model,** so that it fits on a laptop. Larger models may give better answers.
- **It answers one question at a time.** If two people ask together, the second one waits.
- **It is a demo on one computer.** Other computers can't open it, and "today" is always 4 January 2027.

## At a glance

| | |
| --- | --- |
| **Type** | RAG assistant for 27 company documents |
| **AI model** | Google's Gemma 4 (`gemma4:e4b`), an open model. It writes the answers |
| **Search** | By meaning, with Qwen3 Embedding (`qwen3-embedding:0.6b`) and Chroma. By exact words, with SQLite |
| **Built with** | Python, FastAPI and plain web pages |
| **Runs on** | A Windows laptop, with Ollama. No paid service, and no internet after the first download |

## Part of one company

This app is one of six for the same made-up company, Fernhaven Wealth. Five of them pass news to each other, with the CRM in the middle.

![The apps in order: a new client applies in the CRM, Policy admin opens the account, Payments matches the money, the client signs in to the Client portal, the Complaints agent handles a complaint, and the CRM shows the news from all of them](screenshots/apps-together.png)

When a client asks to take money out in the portal, Policy admin handles the request and Payments sends the money.

The five connected apps run together on my laptop.

## My other projects

| Project | What it does |
| --- | --- |
| [CRM](https://github.com/jenozblesson-dev/AI-CRM) | Keeps one record for each client, reads papers and takes on new clients |
| [Policy admin](https://github.com/jenozblesson-dev/AI-Policy-Admin) | Keeps the accounts, withdrawals and charges, and the money laundering reviews |
| [Payments](https://github.com/jenozblesson-dev/AI-Payments) | Matches money that arrives, and sends money out |
| [Client portal](https://github.com/jenozblesson-dev/AI-Client-Portal) | Clients see their account and send requests |
| [Complaints agent](https://github.com/jenozblesson-dev/AI-Complaints-Agent) | Logs complaints, tracks deadlines and prepares the reply |
| [UK AML language model](https://github.com/jenozblesson-dev/AI-UK-AML) | A small language model about UK money laundering rules, trained from scratch. A separate project |

## Run it on your own computer

You need Windows, Python 3.13 and [Ollama](https://ollama.com/).

1. Download this repository.
2. Get the two models: `ollama pull gemma4:e4b` and `ollama pull qwen3-embedding:0.6b`. This is a download of about 7.3 GB.
3. In the folder `App/Programs`, run `python -m venv .venv` and then `.venv\Scripts\pip install -r requirements.txt`.
4. Double-click `Start assistant.bat`. On the first start, one button creates the made-up accounts and shows their passwords once.
5. Sign in as `admin`, and add the files from `App/Shared/Library`.
6. Choose who can open each file with "Change access". Nobody can use a file before that. In the example, file 08 is only for Compliance and for Product and Marketing, 20 only for Compliance, and 24 only for Change. Everyone on the staff can open the others.

Then sign in as `service` and ask: What do I check before I pay a withdrawal?

## Sources and licence

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The full list of sources is in `App/Shared/CREDITS.md`. Gemma 4 and Qwen3 Embedding are used under the Apache 2.0 licence, and are not part of this repository.
