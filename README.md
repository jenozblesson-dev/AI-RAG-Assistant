# AI RAG Assistant

**A private AI assistant for an investment company. Staff ask a question in plain English, and get an answer from the company's own documents, with its source.**

It runs on one laptop. After the first download it needs no internet, so the questions and documents stay on the computer.

![The home page, with one question box and suggested questions](screenshots/home-page.png)

> This is a personal project. Fernhaven Wealth, its staff and its documents are made up. The answers can be wrong, so check the source. It is not financial or legal advice.

## What it is for

A pensions and investments company keeps its rules in many Word, PDF, Excel and PowerPoint files. To answer one question, a person must know which file to open, find the right page, and notice if the file is out of date.

The assistant does that search. It gives a short answer, and it shows the exact lines that the answer comes from, so the person can check it.

## At a glance

| | |
| --- | --- |
| **Type** | RAG assistant. RAG means retrieval-augmented generation: first search the documents, then let the AI write the answer from what was found |
| **Company** | Fernhaven Wealth, a made-up UK pensions and investments company |
| **Documents** | 27 files: 10 Word, 8 PDF, 6 Excel and 3 PowerPoint |
| **Language model (LLM)** | Google's Gemma 4 (`gemma4:e4b`), an open model. It writes the answers |
| **Search model** | Qwen3 Embedding (`qwen3-embedding:0.6b`). It finds text with the same meaning |
| **Search tools** | Chroma for search by meaning, and SQLite for search by exact words |
| **App** | Python, FastAPI and plain web pages |
| **Runs on** | A Windows laptop, with Ollama. No paid service |

## What you can ask

| Team | Example question |
| --- | --- |
| Customer Services | What do I check before I pay a withdrawal? |
| New Business | What papers do I need from two people who open a joint account? |
| Compliance | What events start an early client review? |
| Change | What do we check before a change goes live? |
| Product and Marketing | Who approves an advert before it is published? |
| Everyone | Write a short email to move a meeting |

## What it can do

**Answer from the documents, and show the source.** The lines that fit the answer best are marked.

![An answer about withdrawals, with the lines from the Withdrawals procedure beside it](screenshots/answer-with-source.png)

**Work out a yearly charge.** The program does the sum, not the language model, and it shows each step.

![The yearly charge on 250,000 pounds, worked out from the table of charges](screenshots/answer-with-calculation.png)

**Help with general tasks.** The same question box also helps to write, shorten or explain something. These answers have a clear label, because they don't come from the documents.

![A short email, with the label "Not from company documents"](screenshots/general-question.png)

**Also in the app**

- **Access by team.** Three documents are restricted. The app takes out the documents that a person can't open before it searches.
- **Use without signing in.** Visitors can ask about 11 general documents. The others need a sign-in.
- **Old and new rules.** If two documents give a different rule, it is made to show both and say which one is newer.
- **A clear "not found" message.** It is made to say that it can't find the answer, and not to guess.
- **Admin pages.** An admin can add and remove documents, choose who can open them, manage accounts, and read reported problems.

## What happens when you ask a question

<img src="how-an-answer-is-made.png" width="560" alt="Flow chart: choose between company and general, check access, search in two ways, write the answer with Gemma 4, and show it with its sources">

1. **Choose.** The app decides if the question is about the company or a general task.
2. **Check access.** It leaves out every document that the person's team can't open.
3. **Search.** It searches in two ways and joins the results. Search by meaning can find "money out" when the document says "withdrawal". Search by exact words finds codes and names.
4. **Write.** Gemma 4 gets the question and up to nine of the best passages. Its instruction is to use only those passages.
5. **Show the source.** The app compares the answer with the passages, and shows the document, section, version and date.

## How it was built

1. **Plan.** A written specification with the users, the rules and the checks came first.
2. **Prepare the documents.** 27 made-up company documents were written, based on public UK rules.
3. **Read the files.** The program cuts each file into passages, such as a section, a slide or an Excel row with its headings.
4. **Build in small steps.** Search and answers first, then sign-in and access, then the admin pages and the design.
5. **Check and improve.** Wrong answers on practice questions showed what to improve in the program. The language model was not trained or changed.

## Results

| Test | Right |
| --- | --- |
| Practice questions, marked by the app's own check | 34 of 43 |
| Hidden test of an earlier version, asked once and marked by an AI | 13 of 21. The target was 19 |

The program was improved after the hidden test, and no new hidden test has been done. The 34 of 43 was measured before the newest home page and the general questions were added.

## Limitations

- **It can be wrong or leave something out.** Always open the source.
- **It uses a small language model,** so that it fits on a laptop. Larger models may give better answers.
- **It can choose the wrong side.** A general task about clients is sometimes answered from the company documents.
- **It answers one question at a time.** If two people ask together, the second one waits.
- **It is a demo on one computer.** Other computers can't open it.
- **Its date is fixed.** For the example, "today" is always 4 January 2027.

## Run it on your own computer

You need Windows, Python 3.13 and [Ollama](https://ollama.com/). The two models are a download of about 7.3 GB.

1. Download this repository.
2. Get the two models: `ollama pull gemma4:e4b` and `ollama pull qwen3-embedding:0.6b`.
3. In the folder `How it was built/Programs`, run `python -m venv .venv` and then `.venv\Scripts\pip install -r requirements.txt`.
4. Double-click `Start assistant.bat`. On the first start, one button creates the made-up accounts and shows their new passwords once.
5. Sign in as `admin`, add the files from `Shared/Library`, and choose who can open each one with "Change access". Nobody can use a document before that. This is the access in the example:

   | Who can open it | Documents |
   | --- | --- |
   | Everyone, also without signing in | 01, 02, 03, 04 (both), 05, 06, 07, 15, 18 and 21 |
   | Only Compliance, and Product and Marketing | 08 |
   | Only Compliance | 20 |
   | Only Change | 24 |
   | Everyone who signs in | All the others |

## Files

| Folder | What is in it |
| --- | --- |
| `How it was built/Programs/app` | The assistant |
| `How it was built/Programs/code-tests` | The automatic tests of the program. Four of the 20 files need the two models, and `test_practice_checks.py` also needs the documents in the app |
| `How it was built/Programs/tests` | The 43 practice questions and 5 follow-up questions. The hidden questions are not included, so the final test can't be started from the admin page |
| `How it was built/Shared` | The 27 made-up company documents, and the list of made-up staff, without passwords |
| `screenshots` | The pictures on this page |

## Sources and licence

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The full list of sources is in `How it was built/Shared/CREDITS.md`. Gemma 4 and Qwen3 Embedding are used under the Apache 2.0 licence, and are not part of this repository.
