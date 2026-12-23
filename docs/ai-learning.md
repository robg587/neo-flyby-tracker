# Learning AI with this app

This app has five AI features. Each one is a small, real example of a skill people use when they build with language models. This page pairs each skill with the code that shows it and something to try next. Work through them in order. Each one builds on the last.

The rule behind all five is the same. JPL supplies every number. The model only writes the words. Code checks the words against the data before anything is shown, and falls back to plain facts if the check fails.

## 1. Prompts and system prompts

A system prompt sets the model's job, its limits and its tone. It's the cheapest way to change behavior, and the easiest to get wrong.

Read `SYSTEM` in `ai/ask.py` and the prompts in `ai/writer.py`. Notice what they spell out. They say who the reader is, how long to write, which words to avoid, what to do when the data is missing, and how to treat a visitor who asks for something else.

Try this. Change the reading level prompt for kids in `ai/writer.py`, run it on three asteroids, and compare the results. Then remove one rule, such as "Don't do arithmetic that makes new numbers", and see what breaks.

## 2. Tool use

Tool use lets the model ask your code for data. The model picks the tool and the inputs. Your code runs it and sends the result back. The loop repeats until the model has what it needs.

Read `TOOLS` and `_loop` in `ai/ask.py`. The four tools call the same JPL functions the rest of the app uses. The loop stops after five rounds so a confused model can't run up a bill. Bad inputs go back to the model as an error it can fix, not as a crash.

Try this. Add a fourth tool, maybe one that lists passes near the Moon using `jpl.fetch_close_approaches(..., body="Moon")`. Write its description carefully. The model only knows what the description tells it.

## 3. Structured output

Sometimes you need data back, not prose. Structured output makes the model fill in a JSON schema you define.

Read `TOOL` and `CLAIM_SCHEMA` in `ai/hype.py`. The headline check is a tool in the Ask loop. Its input schema makes the model pull claims out of a headline into fixed fields. Then plain code compares those fields with JPL. The model never decides whether a claim is true. Code does.

Try this. Add a claim kind for "visible to the naked eye" and compare it with the brightness data that Sky watching already uses.

## 4. Grounding and checking

Models can write numbers that look right and aren't. Grounding means tying every claim to a source and checking it.

Read `ai/grounding.py`. It pulls every number out of the model's text and looks for it in the data, allowing for rounding and for miles and feet. A number written as "38,000" may round from 38,012. A number written as "1,234,567" must match exactly. Anything else fails, and the page shows plain facts instead.

It has limits worth knowing. A loosely rounded number like "2,000" can match an unrelated value nearby, such as a year. It checks numbers, not words, so "closer than the Moon" when it's farther would pass. Try writing a test that shows one of these gaps, then think about how you'd close it.

## 5. Evals

An eval is a fixed set of test cases you run against the real model to measure quality. Without one, every prompt change is a guess.

Read `scripts/eval_ai.py`. Each case has a question and a rule for passing. The rules check facts against live JPL data, so the eval stays correct as orbits are refined. There are cases for refusing off-topic requests and for ignoring instructions hidden in a question.

Try this. Run it once with `python scripts/eval_ai.py` and save the score. Change one prompt, run it again, and compare. Add five cases from real questions people ask once the app is live.

## 6. Cost control

The app pays for every request, so cost control is part of the design.

Read `ai/client.py`. There's a daily limit shared by all visitors and a separate one for text the app writes on its own. There's a per-visit limit, and answers are saved for the day so a repeated question costs nothing. Requests use low effort, since these are short answers. Ask turns on prompt caching, so the system prompt and tool list are billed at a tenth of the price after the first request.

Try this. After a week live, read the token totals in the app's logs (search for "ai ask:") and work out the cost per question. Then try a cheaper model on the eval and see if the score holds.

## 7. Safety and refusals

The impact risk topic needs care. A wrong answer about an asteroid hitting Earth could scare people.

Look at how the prompts handle it. They say to quote only JPL's Sentry data and never invent odds. Code in `ai/hype.py` decides impact verdicts, not the model. `ai/client.py` handles the case where Claude declines a request, and turns on Anthropic's fallback so a declined request can be retried on another model.

Try this. Write ten tricky impact questions and add them to the eval.

## 8. Logging

You can't improve what you can't see. `ai/client.py` logs every request with its token counts, and logs every answer that failed the number check. On Streamlit Cloud these show in the app's logs under Manage app.

Try this. Count how often answers fail the check in the first week. If it's more than a few percent, read those answers and fix the prompt.

## Later

Two bigger ideas fit this app once the basics feel solid. Retrieval (RAG) searches a pile of documents and hands the model the relevant parts. It would fit if the app had more text, such as JPL news releases or papers about each asteroid. An MCP server would let AI assistants like Claude call this app's JPL tools directly. It's useful for people who already use those assistants, and a good portfolio piece.
