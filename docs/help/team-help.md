# Working with Fabian
## Team help: news articles and website updates

For a Brighter Evanston • Team guide

Use Slack to request changes; you do not need to edit code or use GitHub. This guide summarizes the repository’s operating manuals, not a certification that every deployment setting or automation is active. The manuals linked at the end are the detailed source of truth.[1][2]

## Start using it now

Post regular messages directly in the relevant Slack channel and mention @fabian, including follow-up confirmations. Do not use threads or the built-in `/help` command.[1][2]

- **Get the guide:** DM `-help`, or post `@fabian -help` in a channel.
- **Add news — #news:** `@fabian Add this article: [link]`. Review the English/Spanish titles and summaries plus source and publication date; then the requester or German replies `@fabian Yes, publish [article title]`.[1]
- **News suggestions — #news (planned):** `add 1, 3` selects items from a numbered list. Review every part of the complete bilingual batch, then the requester or German can approve all parts with one clear yes.[1]
- **Remove news — #news:** `@fabian Remove [article title or link]`. Check the exact match, then the requester or German replies `@fabian Yes, remove [article title]`.[1]
- **Start website work — #website:** `@fabian Start a website update: [describe the change]`. If a sandbox is already open, the change joins that sandbox; nothing goes live yet.[2]
- **Build a page from a mockup — #website:** `@fabian Build this page from the attached mockup.` Fabian copies its text exactly and asks you for anything missing, like a `[day of the event]`.[2]
- **Publish — #website:** `@fabian publish`. Anyone in #website can say it. Fabian publishes the sandbox right away: no vote, no review and no confirmation question. Look at the preview before you say it.[2]

Before every request, Fabian checks whether his operating manual has changed and reads any changes, so he always follows the current rules rather than an older conversation. To save time, he doesn't reread the whole manual when nothing has changed, and he works from short task cards.[3] Reaction-reading capability is never a prerequisite for message-based voting.[2]

## Quick start

- **Get this guide:** send **`-help`** to Fabian. The latest PDF is kept in the GitHub repository at `docs/help/team-help.pdf`. This is a regular message, not the built-in `/help` command.

- **Add or remove a news article:** post in **#news**, mention **@fabian**, and wait for a preview. The requester or German must explicitly confirm before the change is published.[1]
- **Change website content:** post in **#website**, mention **@fabian**, and look at the sandbox yourself. Saying **publish** makes it live immediately.[2]
- **Use top-level messages, never threads.** Keep follow-up answers and confirmations in the relevant channel and identify the article or sandbox when there could be confusion.[1][2]


## What changed in December 2026

- **No more votes.** Saying “@fabian publish” in #website publishes the sandbox right away.[2]
- **No reviews.** Fabian no longer runs reviews, audits or extra checks on website updates; the team looks at the preview instead.[2]
- **Previews are removed automatically** after every publication, and each new update starts from a fresh copy of the live site.[2]
- **Fabian stops when stuck.** If the same step fails twice or he makes no progress for 15 minutes, he says what's blocked and what he needs, and waits.[2]
- **Old page addresses forward to the new pages.** Links from emails, flyers and search results to old pages such as /hearings/ or /home/options/ now open the matching new page.
- **Fabian runs on a smaller, cheaper AI model.** If his work on a website update looks noticeably worse, tell German.

# 1. Add or remove news articles

## Daily news suggestions (planned)

The intended workflow is for Fabian to search for District 65 news every day at **10:00 a.m. Chicago time** and post a numbered list in #news of articles not already on In the news. The schedule and message routing must be set up and verified separately; this guide does not establish that they are active.[1]

To select items, reply in #news with a top-level message such as **`add 1, 3`** (or **`@fabian add 1, 3`**) and identify the suggestions list if there could be confusion. Selecting numbers alone does not approve publication.[1]

For several additions requested together, including direct requests, Fabian can show one complete English/Spanish batch in one or more numbered, ordered top-level #news messages. Review every part; after all parts are delivered and checked, Fabian asks for one approval covering the whole batch. The requester or German can reply **`@fabian yes`**. A plain yes is enough when it is clear which batch it refers to; if not, identify the batch. An earlier request to publish or approval of a procedure is not approval of the articles.[1]

If a part is missing or changed, or you ask for edits or exclusions, Fabian stops and resolves the issue; a revised batch needs a complete new preview and approval. After approval, the batch cannot be changed. Fabian publishes approved entries in order, checking each one individually; a duplicate or problem pauses the remaining batch. You can stop the batch at any time.[1]

## Add an article

**Example request in #news**

> @fabian Please add this article to In the news: [paste the article’s link]

1. **Send the original article link.** Coverage should concern District 65—for example closures, finances, boundaries, childcare, early-childhood programs, board decisions or community responses.[1]
2. **Look for an acknowledgment.** Fabian should respond immediately, check whether the article is already listed, and read the source before preparing the preview.[1]
3. **Review the full preview.** It should show the original headline, an English summary, a Spanish title and summary, the outlet, publication date and article link. Any missing Spanish text or limitations in what Fabian could read should be disclosed.[1]
4. **Request corrections or approve.** For example: “Please change the summary to…” or “@fabian Yes, publish the RoundTable article about Dewey TWI.” A changed preview requires a fresh confirmation. Only the requester or German can confirm; silence is not approval.[1]
5. **Wait for the live confirmation.** After approval, Fabian validates and uploads the entry, checks that it appears on the live site, then posts the English and Spanish page links. For an approved batch, each entry is still checked and published separately.[1]

**Publication dates matter.** Fabian must take the original publication date from the article’s own dateline or publication metadata, in the outlet’s local time—not an update date, URL, search result or today’s date. If the date is unreadable or conflicting, Fabian asks you and waits. A date you provide is identified as user-provided; the full preview still needs approval.[1]

**Blocked or paywalled article?** Fabian may ask for the headline, publication date, another legal link or a summary you supply. If there is not enough content to summarize fairly, you may choose headline-only, provide a summary or skip the article. A duplicate will not be added again.[1]

## Remove an article

**Example requests in #news**

> @fabian Remove the article titled “[full or partial title].”

> @fabian Remove the WTTW article published on [date].

> @fabian Remove this article from In the news: [link]

1. **Identify the article** by link, title, or outlet and date; include a reason if useful.[1]
2. **Check Fabian’s match.** Fabian shows its full title, summary, source, date and link. If several articles match, choose the intended one; Fabian must still obtain explicit approval of the exact removal.[1]
3. **Confirm in #news.** For example: “@fabian Yes, remove [article title].” The requester or German must approve before removal.[1]
4. **Wait for verification.** Fabian removes the entry from both language versions and confirms after checking the live news list.[1]

To stop a pending addition or removal, say “cancel” or “stop.” To restore a removed article, request it in #news; restoring it requires an addition preview and confirmation.[1]

# 2. Request a website update

**A clear channel for the whole team.** Every website message should be brief and have a purpose: your request, preview links or results. Routine checks, technical details, internal learning notices and run-redirection tips stay behind the scenes. Brief “still working” updates remain, and Fabian should clearly explain any blocker or decision that needs your attention. Replies stay in the main channel, never in threads.

## Start or join a sandbox

**Example request in #website**

> @fabian I want to update the website. Please add an FAQ page using the text below, and offer a Spanish version. [paste text]

1. **Describe the change clearly.** Include the existing page link, the exact replacement text or desired outcome, and any images or PDFs.[2]
2. **Fabian acknowledges and prepares the sandbox.** This is a preview copy with a yellow banner, not the live site. Its link has the form https://forabrighterevanston.org/sandbox/<id>/ . Only one sandbox can be open at a time; further requests join the existing update.[2]
3. **Review the sandbox and request edits.** Anyone in #website can contribute, not just the original requester. Nothing in the sandbox is published to the live site merely because it looks finished.[2]
4. **Review both languages when available.** Spanish is encouraged but not mandatory for website updates. Fabian should offer a translation when English content changes without Spanish.[2]

The sandbox stays open until someone publishes or destroys it; inactivity alone does not close it. News remains managed through #news, and the sandbox is intended to show the current live news list.[2]

## What you can request

**Site icon:** the small emblem in browser tabs and Google results is shared across the website, including both languages. It is separate from each page's sharing card. Google controls when its search results refresh and does not guarantee that an icon appears; a Search Console owner can request a homepage recrawl.[2]

- New pages and changes to ordinary page content.[2]
- Every new page includes its own sharing card: a relevant image, page-specific title and short description. Fabian prepares these with the page and shows them in the preview. English and Spanish versions get matching copy and, when the artwork has text, matching images. Publishing covers the page and card together; existing pages are not changed automatically.[2]
- New or updated templates: the shared building blocks that arrange page sections, headers, menus and footers. These need **no extra permission from German**. They follow the same sandbox and publish as other website updates.[2]
- Supported text changes on built-in pages, such as home-page wording, next-meeting information and news-page labels.[2]
- Wording on the referendum pledge: the pledge card and counter, the pledge page and the "Put the pledge on your site" page, in English and Spanish. These go through the normal preview and publish. The pledge's settings need a yes from German or Kerstin.[2]
- Images (JPG, PNG, WebP, GIF, SVG), videos (MP4, WebM, MOV), audio (MP3) and documents (PDF, Word, Excel, PowerPoint, CSV). Files over 5 MB load slowly on phones, and GitHub can't store files over 100 MB. Fabian should resize photos and strip location metadata before adding them.[2]

**Changes that need a yes from German or Kerstin:** styles and scripts, site and build settings, calendar files, deleting published pages or templates, redirects, code or forms inside pages, and the pledge's settings (where pledges are stored, the Mailchimp signup and the pledge links). Fabian asks once; a yes from German or Kerstin in #website or a direct message is enough, and he records it with the change. No separate approval files, pinned versions or extra AI reviews are needed. Everything else, including new pages, templates, menus and page text, is normal team work.[2]

**Approval example (only German or Kerstin):**
> @fabian Yes, go ahead with the new menu colors.

**Useful follow-ups in #website**

> @fabian What has changed in the sandbox?

> @fabian Replace the second paragraph on [page] with: [exact text]

> @fabian Add the Spanish version too.

> @fabian Undo the last change.

## Build or update a page from a mockup

A mockup is a file showing what a page should look like, such as an HTML page, an image or a PDF.

**Example request in #website**

> @fabian Please build a new rally page from the attached mockup.

1. **Say it's a mockup.** Fabian never assumes a shared file is a mockup. If your message doesn't say so, he asks whether to build from it, add it to the page as it is, or keep it just for reference.[2]
2. **Agree what matters.** Fabian lists what he sees: the text, the layout, the style, the pictures, the links and buttons, and the Spanish. He says how he'll use each one. By default he follows the layout with the site's own style; pictures are used only if you confirm they're final and send the original files. Tell him what to change.[2]
3. **Fill in what's missing.** Fabian lists every gap in the mockup in one message, for example `[day of the event]`, “TBD”, sample text or a button with no destination. He never fills a gap by guessing or from other pages. He may suggest an answer, but uses it only if you say yes. The update can't be published until every gap is filled.[2]
4. **The text is copied exactly.** Every word, number, capital letter and punctuation mark from the mockup appears on the page as written. Fabian doesn't fix typos on his own; he asks you. Text the site needs that the mockup doesn't have, such as the page's description for search results, is labeled as written by Fabian so you can change it. A checking tool confirms the page matches the mockup before you see the preview.[2]
5. **Publish as usual.** He uses the normal preview, Spanish offer and sharing card; this adds no separate approval step. Compare the preview with your mockup yourself and ask for any fixes before anyone says publish.[2]

**Tips:** send the original file rather than a screenshot of it. Mark anything not final with brackets, like `[photo of the rally]`. If the mockup has its own menu or footer, that's ignored unless you ask for a menu change.

# 3. Publish website changes

## Say "publish"

When the sandbox looks right, post **“@fabian publish”** in #website. Anyone in the channel can say it, and that one message is all it takes: **there is no vote, no review and no confirmation question.** Fabian brings the sandbox up to date, puts it live and posts the live links.[2]

**You are the review.** Fabian is not allowed to review, audit, verify, screenshot or re-check the update, himself or with other AI sessions, before or after publishing. Open the preview links, on a phone too, before anyone says publish. For a new page, look at its sharing image, title and description as well; an app may still show an older cached preview.[2]

Sharing cards can also be updated for existing pages without changing their on-page headlines or text. Fabian should use the approved designs and wording and change every affected language version.[2]

**Two things can still stop a publish:** an automatic safety check that blocks only what would break the site or leak something (a change to the news list, a password or key in the files, a page template left broken, two pages with the same address, a file too large for GitHub; Fabian fixes those first), and changes that need a yes from German or Kerstin (styles and scripts, site settings, deletions, redirects, pledge settings, or code from a website the site doesn't use yet; see “What you can request”). When German or Kerstin asks for such a change themselves, that request is the yes. Otherwise Fabian asks once, usually while the change is being made, and publishes as soon as one of them answers.[2]

## After publishing

Fabian publishes without changing the news list and posts the live links. He does not check the live pages; if something looks wrong, tell him in #website.[2]

**The preview is always removed after publishing.** Fabian deletes it and his working copies right away, and the site also removes any preview whose changes have reached the live site automatically. The next update always starts from a fresh copy of the live site, and Fabian starts it in a fresh conversation so old details don't carry over.[2]

## Restart, destroy or roll back

- **Restart:** “@fabian Restart [sandbox name].” Discards sandbox changes and returns it to the current live version, while keeping a sandbox available.[2]
- **Destroy:** “@fabian Destroy [sandbox name].” Removes the sandbox and its changes; the live site is not changed.[2]
- **Confirmation:** Both actions require Fabian to describe what will be lost and obtain a “yes” in #website. Anyone in that channel may confirm.[2]
- **Roll back a published update:** Contact German. Only German can request a rollback through his DM with Fabian, and he must confirm the particular update before it is undone.[2]

# 4. Progress, problems and useful links

## What to expect from Fabian

Fabian should acknowledge before starting, mention the requester, use top-level messages, and keep an editable status message current. During long waits, there should be an update at least once a minute. A separate final message confirms the actual result.[1][2]

- **👀** Request seen / work started.[1][2]
- **⏳** Work or publication in progress.[1][2]
- **✅** The relevant task is complete.[1][2]
- **⚠️** A problem or a question needing an answer; while awaiting a preview confirmation, 👀 may also remain.[1]

Reactions and progress messages never substitute for an article confirmation or a website “publish” message.[1][2]

## If something goes wrong

- **No acknowledgment:** Mention @fabian in the correct channel and ask German to check access if there is still no response. A Slack API connection working does not by itself mean every team member’s messages are authorized. Do not share tokens or passwords in the channel. This is an operational troubleshooting recommendation.
- **Preview is wrong:** Request corrections before confirming. For news, approve the revised preview—not an earlier version.[1]
- **Changes are not visible:** Wait for the completion message, then refresh. News builds usually take 1–2 minutes and sandbox builds about 2–3 minutes, but these are estimates; news caching can last up to ten minutes. If a build is still missing after ten minutes, ask Fabian to check its status.[1][2]
- **Conflicting edits, failed builds or permission problems:** Fabian should explain the blocker and involve German where required rather than silently continuing.[1][2]
- **Fabian is stuck:** if the same step fails twice or he makes no progress for 15 minutes, Fabian stops, says in plain words what is blocked and what he needs, and waits. He does not keep trying workarounds in silence.[2]

## Useful links

- Live website: https://forabrighterevanston.org/
- English news: https://forabrighterevanston.org/home/in-the-news/
- Spanish news: https://forabrighterevanston.org/es/noticias/

## Administrator readiness checklist

Before relying on the workflow for the whole team, verify that the intended requesters are authorized, Fabian receives messages in both channels, and the sandbox builds and automatic preview clean-up operate as documented. For daily news suggestions, also verify the Chicago-time schedule, #news delivery and selection routing separately. GitHub Pages must use **GitHub Actions** as its build/deployment source for the sandbox workflow; merging the files alone does not establish that setup is complete.[1][2]

This guide does not change Slack access, deployment settings or the website. Changes to Fabian’s user-facing functionality require a review of this guide and a regenerated PDF in the same update.

## Sources

[1] https://github.com/germanespinosa/for-a-brighter-evanston/blob/main/docs/agents/fabian-news.md
[2] https://github.com/germanespinosa/for-a-brighter-evanston/blob/main/docs/agents/fabian-website.md
[3] https://github.com/germanespinosa/for-a-brighter-evanston/blob/main/docs/agents/fabian-website-cards.md
