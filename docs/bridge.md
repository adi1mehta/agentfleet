# The bridge

The bridge is a local page for the missions your Claude Code sessions work on: a strip of every mission with its ships and a count of what waits on you, the open mission's items on the left in the order to take them, and a reader with the item you opened and a box to send orders. Each session is a ship, at the repo it works in. New mission starts a lead session in the background, without a terminal. Start it yourself with `python3 bridge/serve.py` (`--port` to move it off 1701); it opens its page in your default browser. Keep that tab. The tab's title counts the hails waiting for you, such as "(2) Bridge".

## The bridge pairs your default browser each time it starts

Each start makes a one-time link, `http://127.0.0.1:1701/#pair=<code>`, opens it in your default browser and prints it. The page that opens it trades the code for the bridge's key, and the address bar drops back to `http://127.0.0.1:1701/`. A bridge tab already open in that browser reads the key from the browser's storage, so it is paired again too, and the new tab then closes itself if the browser lets it. An unpaired page shows the strip with each mission's ships and their states under "This browser isn't paired": no counts, items, messages, conversations, answers, search or New mission.

The link works once. To keep the bridge in another browser, start it with `BROWSER='open -a <App> %s'`; to open the link yourself, as over SSH, start it with `BROWSER=true`, which opens nothing, and open the printed link.

## The strip holds missions, by what waits on you

A session on no mission is a mission of one, named after its ship. The strip across the top holds every mission in this order, and the search box beside it keeps the missions that have every word you type in their name, a ship's name or repo, or the text of what waits on you, such as a pull request's title or a step's number.

| Place | Missions | Order among them |
|---|---|---|
| Your steps | The steps no running session waits on, such as one whose ship left; steps about this machine go here too | First, while there is one |
| Starting | A mission you started whose lead hasn't joined yet, or whose lead couldn't start | As you started them |
| Waiting on you | A mission with a hail, then a step, then a docking request | Longest wait first |
| Reports in | A mission with reports you haven't read | Newest report first |
| Quiet | Nothing waits on you; the mission is dimmed unless one of its ships is working | Missions with a lead, then missions of one |

Each mission shows its name, a button for each ship, and a count for each kind of message waiting, such as 1 hail, 2 to dock, 2 steps and 11 reports. Clicking its name opens it, and clicking a ship opens its mission and its conversation. A working ship has a light blue border with a white light moving around it, and the others a dim one; a red square on a ship's corner means something of it waits on you, anything but a report. Its chip on the mission's page shows the same. The page fits a laptop window, 1490 by 765 pixels, without scrolling the page itself; the strip scrolls sideways when it holds more missions than fit.

## The left column lists the open mission's items in order

The column on the left belongs to the mission you opened, else the one whose card is open, else the first in the strip that waits on you. It has the mission's name, who leads it and where its ships are, then:

| Row | Shows | Order |
|---|---|---|
| Briefing | The first sentence of where the mission's briefing says it stands, else how many reports came since you looked, else its lead's last order; clicking it shows the briefing in the reader | Always first |
| Reply | A ship's report that answers an order you sent from the bridge | First among the items |
| Update | A ship's report that ends a turn in which it pushed to one of its open pull requests, as "Update · checkout at api", once that pull request's Review line says what review ran again; at once for a turn the bridge sent it to fix its pull request | With replies |
| Refused call | The tool call auto mode refused as a ship's turn ended, as "Auto mode refused Bash: git push -u origin refunds"; the turn's report or question is its own row | With replies |
| Hail | A picker, permission prompt, question or worker request | Then hails |
| Docking request | A pull request whose description's last `Review:` line says what review ran, such as `Review: full at abc123`, with how it stands and a "GitHub ↗" link that opens it in a new tab. Until then it shows only above its ship's messages, except one a ship that ended left open, which stays on its mission's list whatever the line says | Then pull requests and steps, in the briefing's order |
| Step | Something only you can do, with its number, as "Step 12 · checkout at api" | |
| Release checklist | The link a ship pinned with `agentfleet checklist '<link>'`, with "Open ↗", which opens it in a new tab, and Dismiss. It doesn't count as waiting on you and never opens in the reader | Below the list, where it stays in view while the list scrolls; once per link however many of the mission's ships pinned it |

The briefing's model call also returns the order to take the mission's open pull requests and steps in, a step after the pull request it waits on. Items it doesn't name, such as a pull request opened since it was written, follow it: pull requests, then steps. Without a briefing, pull requests come before steps. Within each kind, what waits longest comes first, except replies and updates, newest first. Clicking a row opens it in the reader; the open one is highlighted. Other reports don't get rows: the briefing shows them.

## Opening a mission puts its first item in the reader

The reader shows one thing at a time: the item open as the card, with the ship and place it comes from, where you answer it; or, with no item open or after you click Briefing, the mission's briefing page:

| Part of the briefing page | Shows |
|---|---|
| Heading | Its name, who leads it and where its ships are |
| Waits on you | How many hails, docking requests and steps wait, listed on the left |
| Ships | A chip for each ship with its role and state, the first line of its latest message, and, once its turn ends, the background work it waits on, such as "Waiting on full test suite and Review the diff"; clicking one opens its conversation |
| Ended | A dashed chip for each ship of the mission that stopped or exited, with "Left 2 changed files" when the bridge stopped it with uncommitted changes in its folder, and Resume |
| Briefing | The mission's briefing, or for a mission of one its ship's, headed with how many reports its ships sent since they joined and how many you haven't read, with the reports it hasn't taken in yet folded under it, one click each, and any unread report it doesn't cover, such as an API error; with no briefing yet, the reports since you looked |
| End mission | Ends it; a mission of one has "Open the conversation" instead while nothing waits |

The order box under the reader sends to the card's ship, or with no card to the lead, and says so.

- **The first item opens by itself.** When the page loads, the reader is on the first mission that waits on you, with its first item open as the card. Answering it, Done or Dismiss opens the mission's next one, and once none is left, the first other mission that waits on you; with none anywhere, the reader shows the mission's briefing page. Nothing opens while you are typing an order.
- **A reply to your order opens as the card.** When a ship ends the turn that answers an order you sent from the bridge, its report shows as "Reply to your order: <your order's first line>", first in the list, and takes the place of a card that opened by itself; a card you clicked stays. "Got it" marks it read. An order you typed in the terminal gets no reply card: its report goes to the briefing, unless the turn pushed to a pull request.
- **An update to a pull request opens as the card too, once its review ran.** When a ship ends a turn in which it pushed to the branch of one of its open pull requests, its report waits as an ordinary report, in the briefing and the ship's conversation, until the last `Review:` line of that pull request's description says what review ran with a value the bridge first saw after the turn began: the ship ends a turn with "pushed, waiting on the reviewer", and the card comes once it rewrites the line, within about a minute. A turn that rewrote the line before it ended shows its card as it ends, also when a background task's notice joined the turn after. A turn the bridge sent the ship to fix its pull request shows its card as it ends, whether or not it pushed. If you read the waiting report by leaving its mission, it still opens as the card once the line changes, also when the line changed in the two seconds before the page showed it; a pull request of its that merges or closes comes off it first, and one its text names reads it for good. A prompt you type reads it for good, and so does an order you sent after it, so its card doesn't come back. The report then shows as "Update to PR 42 after: <the first line of the prompt you typed>", "after its checks failed: lint" when the bridge sent it back to fix them, or just "Update to PR 42" when a background task or another session started the turn, with the pull request's state and "Open on GitHub". Opening it on GitHub or "Got it" marks it read, and so does the pull request merging or closing. A newer update to the same pull request takes the pull request off the older report, read or not, which stays an ordinary report. A reply to your order that also pushed opens at once, stays a reply and gains the pull request's state and link, but only "Got it" marks it read. Updates count in the tab title with hails, and so does a pull request on the list still failing after 3 fixes. A push GitHub refused, or one to a branch with no open pull request of the ship's, leaves an ordinary report.
- **A call auto mode refused opens as the card.** When a ship's turn ends and its last tool call is one auto mode refused, its terminal shows "Blocked by auto mode", and `/permissions` lists it under Recently blocked with the other calls auto mode refused lately, any of which you can approve there. The bridge shows a card, "Refused by auto mode", with the call as a permission hail names it, such as "Bash: git push -u origin refunds", and the reason auto mode gave, under "Allow it with /permissions in its terminal, or send checkout an order below", which names the `claude attach` command for a background session. The ship gets the red square, the card sorts with replies and takes the place of a card that opened by itself, and it counts in the tab title as a hail. It stays until you send the ship an order or a prompt, dismiss it, the ship ends another turn on a refused call, or the session exits. The turn's reply stays its own report or question, so a lead, a briefing and an update card read it as any other. A turn that made other calls after the refused one shows no card, since the session went on without it, working around it or asking you, though Recently blocked still lists it; and a turn that another session or a background task starts never finds the refusal of the turn before it.
- **Long text folds** to about 15 lines, a hail's or pull request's words included, with "Show more" under it; the reader keeps it open until the bridge restarts.
- **Reports count as read once you leave the mission,** for another mission or Today, if the reader showed them: you opened the briefing page, opened the mission with nothing waiting, or answered its last wait on its page with nothing waiting anywhere else. A mission the reader only passed through isn't marked, nor is one whose last wait you answered in a conversation or in the terminal, and sending its lead a prompt reads them too, for good: a report a prompt reads doesn't come back as an update card. A report that became an update card after you read it as a report stays until you open it as the card.
- **A card you clicked stays open** when something new arrives. If it is answered or closed elsewhere meanwhile, it stays readable without its buttons and says so; a card that opened by itself gives way to the next, as if you had answered it, once you aren't typing an order to its ship.
- **A card ignores the mouse for its first 0.7 seconds** when it takes another one's place, the next mission's included, with its buttons dimmed, so a double click on one message can't press Allow on the next. The same happens when the pull requests and pages above it appear, change size or go, and when anything else on the page moves it, such as, on a phone, a new item in the list above it.
- **Undo** shows under the list after you dismiss a message, until you open another message. It puts the message back and opens it again, also after the reader moved on to the next mission, unless you went to another message or mission meanwhile.
- **"Open the conversation"** puts the ship's conversation in the reader, with its hails at the end, beside the list.

## A briefing tracks what you asked for and where the work stands

Once a ship has two reports, the bridge writes it a briefing, one for a whole mission, and the Briefing row at the top of its list shows the first sentence of where it stands. The briefing covers the ship or mission since it started, across days. The briefing page shows:

| Part | Says | Comes from |
|---|---|---|
| Your directions | One line per thing you asked for, with a link to its pull request, grouped by status in this order: Waiting on you, In review, In progress, Agreed not built, Done, Answered. Each group shows its count and folds; Done and Answered start folded, and a group you open or fold stays that way on every briefing, also after a reload. Every direction since the ship or mission started, those done or answered on earlier days included | The model, from your prompts and the ships' reports |
| Where it stands | What is done, what comes next in order, and what waits on you | The model |
| Waits on you | The ship's hails, steps and pull requests, each opening where you answer it | The fleet log |

Your directions are what you told the ships: prompts you typed in a ship's terminal, orders you sent from the bridge, and your answers to their pickers, with each question. The bridge reads them from each ship's transcript, the newest 100 of each. A session that joins a mission from no mission brings every direction you gave it, since those were its own briefing's; one that moves from another mission brings only those since it moved, since the earlier ones stay with that mission. This holds for `agentfleet mission`, `agentfleet mission join` and Add a ship alike. A session whose mission ended and that was told so is on no mission again. A worker's typed prompts come from its lead, so only your bridge orders and answers to it count.

Under it, "2 reports not in the briefing" lists, folded, the reports it hasn't taken in: those newer than its last update, and those from a ship it doesn't cover, such as an API error. The reports it took in are in the briefing and in each ship's conversation. Reports count as read once you leave a mission whose briefing page you saw. Sending the ship a prompt reads them too, and the briefing stays.

| When | What happens |
|---|---|
| A ship's second report arrives, on any day | The bridge starts its briefing; one report alone shows as itself |
| A ship ends a turn, or takes a prompt or an order | The briefing is rewritten at most every 5 minutes, and only when something came in, so a quiet night runs nothing; until then it says "It takes in 2 new reports at the next update" |
| You open its mission while reports newer than it wait | It says "Updating with 2 new reports", and the update runs at once |
| A pull request of the ship merges or closes, or a step it waits on is done or closed | The next update gets it from the fleet log |
| A new day starts | Yesterday's briefing stays on the page, and its first update today starts from it. Directions still open carry over, and those done or answered on earlier days stay under Done and Answered |
| The model call fails, offline or at your plan's limit | The last briefing stays with "Not updated since 10:30" and why; it's tried again 5 minutes later, or when you open it |

The bridge writes briefings with `claude -p` on your sign-in and default model, with no tools, hooks or instructions files, so they count against your plan like a session does. Each update is one call with the last briefing and what came after it, so a busy day doesn't grow one long session. A mission still starting gets none until its lead joins; its page lists its ships' unread reports. A briefing knows only what your directions, the reports and the log say, and may repeat words they quote, such as a pull request description; it goes only to the paired page.

## A mission shows the sessions on one piece of work as one

You start a mission with New mission on the bridge, or a session you tell to lead one runs `agentfleet mission 'Account pages'` and tells each session it hands work to to run `agentfleet mission join 'Account pages'`.

| Who acts | Where | What happens |
|---|---|---|
| The lead runs `agentfleet mission 'Account pages'` | Its terminal | The mission starts with it as lead, and the command prints how the others join. A name that is already open joins that mission instead and says who leads |
| A session runs `agentfleet mission join 'Account pages'` | Its terminal | It's on the mission, and its reports count toward the mission from now; your directions to it count as under the briefing. A session is on one mission at a time, so joining another moves it. A name that isn't open fails and lists the open missions |
| A session runs `agentfleet missions` | Its terminal | Each open mission with its lead and ships, "(left)" after one that exited |
| The mission's ships report | The strip and the briefing page | Their reports count on the mission in the strip and show on its briefing page, with the ship before each. Once the mission has two reports, it has a briefing, written from all of its ships' reports since each joined, with the ship of each; its ships get no briefing of their own |
| You open the mission in the strip | The left column and the reader | Its items on the left, the first open as the card; the Briefing row shows its lead and ships, its briefing and End mission. The order box sends to the card's ship, or with no card to the lead, and says so |
| A pull request of a ship on the mission merges or closes | The ship and the lead | The ship gets its notice as always. The lead gets a line with the ship and the link, to update its plan; it cleans up nothing. Every notice the lead gets, its own pull requests' included, ends by asking it to run `agentfleet mission end` once the mission's work is done |
| The lead runs `agentfleet mission end` | Its terminal | The mission ends as with End mission, and the command says what the bridge stops; the lead itself is stopped after this turn if it runs in the background. A lead that moved to another mission still ends the one it leads. Another session on the mission that runs it is told who leads, and the mission stays open |
| A ship on the mission exits, and maybe resumes | The strip | It stays on the mission, and its reports stay with the mission. Once none of the mission's ships runs, the mission moves under "Ended today" until the day ends, and it shows again when one resumes |
| You press End mission | The reader | The mission ends and the reports you opened on it count as read. Each of its ships that Claude Code lists as a background session is stopped with `claude stop` once its turn ends, within seconds for an idle one; its conversation and worktree stay. Each one in a terminal is told the mission ended, at its next tool call or waking it, and asked to say where its part stands; it leaves the mission and becomes a mission of one with its own briefing, and you close it there. A session that leads another open mission is neither stopped nor told. A background session takes no order or notice while the bridge stops it, here or from its page (pressing Stop on one the bridge is stopping starts no second stop), so an order you send then comes back as not taken. Starting a mission by the same name starts a new one |
| You open "Ended today", the last entry in the strip | The left column and the reader | The left lists the missions that ended today, or whose ships all stopped or exited today, each with how many ships it had and since when it's quiet, and under each the pull requests and unread reports its ships left; a member in a terminal that heard the news is no longer one of them. Opening one shows its ships, each with Resume |
| A background session that never joined a mission stops or exits, such as one you started with `claude --bg` and press Stop on | "Ended today" | It shows there as a mission of one, "Mission of one, ended", with Resume, until the day ends; Resume brings it back to the strip as a mission of one. A terminal session on no mission that you close isn't listed: you closed it, and `claude --resume` there brings it back |
| You press Resume on a ship of a mission under "Ended today" | The bridge | Once the ship starts, the mission opens again, and the ships still running on it that hadn't stopped yet aren't stopped; a session in a terminal that heard the news stays off it, apart from the mission's lead, which is back on it unless it moved to another open mission. When a mission by the same name opened meanwhile, the ship joins that one instead. A ship that fails to start leaves the mission ended |

## New mission starts its lead in the background

New mission at the top opens a form: what the mission is for, its repos, its name, and screenshots.

| Who acts | Where | What happens |
|---|---|---|
| You type what it's for | The form | The name fills in from its first sentence, until you type a name yourself |
| You pick repos | The form | The repos list every repo a session ran in, newest first. The form shows the folder the lead starts in, the first one you pick, and its first prompt names the others' folders |
| You paste or drop screenshots | The form | Each is saved in `agentfleet-attachments` in the system's temp folder (`$TMPDIR` on macOS), readable only by you, until the computer restarts, and shows as a thumbnail with × to remove it. Start mission waits while one is saving. When the bridge refuses one, such as a picture over 11 MB, the form says so and leaves it out |
| You press Start mission | The bridge | The mission shows as "Starting" in the strip, and opens. The bridge runs `claude --bg` in the first repo with what you typed, the repos and the screenshots' paths as its first prompt, and the lead joins the mission as its lead within seconds |
| A mission by that name is open, or something is missing | The form | It says so and starts nothing |
| Claude Code was never opened in the first repo, or `claude --bg` fails | The reader | The mission says "Its lead didn't start" with Claude Code's reason, such as "Workspace not trusted. Run `claude` in ~/projects/web once and accept the trust prompt"; Dismiss drops it |
| You press Try again on a mission whose lead didn't start | The reader | The bridge starts its lead again with what you typed, the repos and the screenshots' paths, and the mission shows as starting until the lead joins, or the new reason if it fails again. A screenshot doesn't survive a restart of the computer, so after one the lead gets its path without the picture |

A screenshot pasted or dropped on a ship's order box, or on the box under a picker's question, goes with it the same way: a thumbnail by the box until you send, and the order, or that question's answer after the option you picked, ends with the screenshots' paths. Send and Enter wait while one is saving, and a refused one is left out with a note by the box. The ship opens it without asking you, since `setup` lets every session read that folder, the ones the bridge starts included.

## Add a ship puts another session on a running mission

A mission's Briefing page ends its ship chips with Add a ship, on an open mission whose lead has joined. A mission still starting, one whose lead didn't start, a mission of one and "Ended today" have none.

| Who acts | Where | What happens |
|---|---|---|
| You press Add a ship | The mission's Briefing page | A form with Start a session and Bring a running session |
| You pick a repo, type what it should do, add screenshots if you like, and press Start | The form | The repos list the mission's ships' repos first, then every other repo a session ran in. The bridge runs `claude --bg --name <repo>-<n>` in the repo with your words, then the mission, its lead and that it reports to you, as its first prompt. A chip, "Starting in api", shows under the mission until the session joins, within seconds |
| The session starts | The mission | It's a ship on the mission: its reports, hails and pull requests show there and go to you, not to the lead. It counts toward no lead's four workers and isn't stopped after its merge; it stops when the mission ends or you press Stop. The lead hears, at its next tool call or once its turn ends, "The user started api-1 in api", with your words |
| Claude Code was never opened in the repo, or `claude --bg` fails | The mission's chips | The chip shows Claude Code's reason, such as "Workspace not trusted. Run `claude` in ~/projects/api once and accept the trust prompt", with Dismiss. A failed start gives its name back, unless a later start in that repo took a higher number |
| A start never joins, such as a session that ended before its first prompt | The mission's chips | "Starting in api" stays, and Dismiss, which every starting chip has, drops it; a session that joins after all still shows as a ship |
| The mission ends while the session starts | The bridge | The session joins it and is stopped once its first turn ends, as the mission's other background sessions are |
| You pick a running session and press Bring | The form | The list holds every running session not on this mission, "accounts-api, on Billing" for one on another mission. A lead of an open mission and any lead's worker are greyed out with why, such as "leads Billing", and the bridge refuses them too. The ship moves at once with its pull requests, steps, hails and unread reports, and a mission of one leaves the strip |
| The session you brought takes its next tool call, or you send it a prompt | Its conversation | A line from the bridge says it is on the mission now, who leads it, and the mission it left; it approves nothing. Bringing it doesn't wake it |
| The lead, and the lead of the mission it left | Their conversations | Each hears one line, at its next tool call or once its turn ends: "The user moved accounts-api (api) onto your mission from the mission Billing", or "off your mission to the mission Sign-in pages" |

A session you add stays on the mission when it exits and resumes, as every ship does, and a compaction that starts it again with the same variable leaves it where you last moved it.

## Today writes the day's summary

The Today button next to the summary at the top shows, across ships, what merged or closed today, the steps done and still open with their numbers, and what waits on you, all from the fleet log, under a few sentences the model writes from each ship's or mission's briefing and the reports newer than it, or its reports when it has none. A ship's reports from after it joined an open mission go in with the mission's. Pressing Today again while it's being written does nothing. A day with no report, merge, close or done step says so without a model call. The summary is written only when you press the button.

## A ship's pull requests and pages show above its messages

Above a message or a conversation, the reader has a link for each pull request the ship has open, except one already open in the reader, with how it stands; each opens the pull request on GitHub in a new tab. That includes the ones not on the list yet, whose Review line isn't filled in or whose ship is still in the turn that opened them, while the ship runs; those count nowhere: not in the strip, the ship's state, the summary or the tab title. Beside them are links to the two pages the ship made or changed last, each opening in a new tab; "+3 pages" lists the rest until the reader shows another ship. A mission's Briefing page, a mission of one's included, has the same links for the pages of all its running ships, the two changed last first, without the pull requests, which are rows on the left there. Pages show only there: they add nothing to the list or its counts.

- **A pull request's row opens it as the card:** its title, how it stands, its checks, its size, whether it is a draft, "Open on GitHub", the newest message its own ship wrote that names it, by link, `#N` or "PR N", between tool calls or at the end of a turn, so the card says where the pull request stands rather than what the ship said when it opened it, and what other ships last said about it. Only the paragraphs, or the list items, that name it show, so a turn that went on to other work doesn't fill its card. The description stays on GitHub.
- **What other ships said:** each other ship's latest report or question, since the pull request opened, that names it by link or `repo#N`, also once read or after that ship left. Only the paragraphs, or the list items, that name it show.
- **How it stands** shows on its link, its row in the mission and its card, as the first label that fits. Nothing shows until GitHub first answers. When the bridge sent the ship back to fix failing checks or a conflict, the row adds "Sent to the ship", and "Still failing after 3 fixes" once it stopped sending it back.

| Label | When |
|---|---|
| `2 checks failed`, with their names on the card | A check's latest run ended in failure, error, timeout, startup failure or "action required"; a skipped or cancelled one doesn't count |
| Has conflicts | GitHub can't merge it into its base |
| Checks running | A check hasn't finished |
| Draft | It is a draft |
| Ready to merge | GitHub's merge state is clean |
| Ready for review | Anything else, such as a required review that's missing |

## A mission's lead starts workers, and they report to it

| Who acts | Where | What happens |
|---|---|---|
| The lead runs `agentfleet worker '<repo>' '<what to do>'` | Its shell | The bridge starts a Claude session with `claude --bg` in that repo, named like `web-worker-1`, with the lead's words and a line saying whose mission it works on as its first prompt. It joins the mission within seconds and shows in the strip and on the mission's page as "Claude worker at web". The command prints the name; with the bridge off, the request waits until the bridge starts, and while the lead isn't running, until it is |
| The lead asks for a fifth running worker, counting those it asked for on any mission, or one in a repo no ship of the mission runs in and the mission didn't start in | The mission's page | A card, "Worker request", with the lead's words, why it waits, Start and Decline. Start runs the worker past those limits; neither can be undone. The lead hears which at its next tool call, or once it ends its turn |
| A worker ends a turn with a report, or on a question about the work | The lead's next tool call, or its next turn | The lead gets it quoted under a line saying it is that worker's words, never approval; the question isn't sent back for a picker. It also shows with the mission's reports. The lead answers with `agentfleet tell '<worker>' '<text>'`, which the worker gets at its next tool call, or once it ends its turn, introduced as from the lead, while the lead still leads its mission. A worker can't start or join a mission or ask for workers |
| A worker opens a picker or permission prompt, files a step or opens a pull request | The mission's page | It comes to you as any ship's does, with "(Claude)" beside the worker's name |
| A worker's pull request merges | The worker's next tool call, or its next turn; the lead's too | The worker gets the merge notice, and the lead's line about it says, while the worker runs, that the bridge stops it after the turn that does its merge steps. Once that turn ends, the bridge runs `claude stop` on the worker if Claude Code lists it as a background session, unless another of its pull requests is still open, one merged that it hasn't heard of yet, an API error ended that turn, a hail or step of it waits on you, or it hasn't yet heard of a step you did or a message from its lead; then it waits for those. Its conversation and worktree stay |
| The lead runs `agentfleet worker end '<worker>'` | The bridge | Once the worker's turn ends, the bridge runs `claude stop` on it; its conversation and worktree stay |
| You open a background session's conversation, a worker's or a lead's the bridge started, and press Stop | The bridge | The bridge runs `claude stop` on it now. A session in a terminal has no Stop; you close it there |
| You open a background session's conversation | Its heading | `claude attach <id>` with Copy: run it in a terminal to open the session there |
| A ship stops or exits | The mission's Briefing page | Its chip moves under Ended. When the bridge stopped it in a worktree, the chip counts the files the worktree has uncommitted (`git status`); changes in a repo's main checkout, which other sessions share, aren't counted. Its open pull requests stay in the mission's list until they merge or close |
| You press Resume on an ended ship, under its mission or "Ended today" | The bridge | The bridge runs `claude --bg --resume <id>` in the folder Claude Code keeps the session's conversation under, which is the worktree for a session that entered one, with a first prompt asking it to say where its part stands and wait for your orders; unlike a prompt you type, it reads none of its reports. It joins the strip on its mission within seconds. Resume is refused while the session still runs, or when its folder is gone, and a second press while one runs finds the session it started |

## Where each thing comes from and what clears it

| You see | It comes from | It clears when |
|---|---|---|
| A ship in the strip | `claude agents --json`, read every few seconds, and the `SessionStart` hook | The session exits (`SessionEnd`) or drops out of `claude agents`; its log stays, so a resumed session that still has a pull request open asks to dock again |
| A ship under way, with your prompt's first line on its mission's Briefing row while nothing else fills it | `UserPromptSubmit`; a prompt that a background task or another session sent starts a turn without replacing your line or reading the reports. A message you type in the terminal while the turn runs becomes the ship's last order, but the turn goes on: its picker or permission hail and what it already sent back stay | The turn ends (`Stop`) and no background task runs |
| A ship's latest line on its chip | Each tool call of the ship's own (`PreToolUse`, `PermissionRequest`, `PostToolUse`) reads the newest message in the last megabyte of its transcript; `Stop` takes the turn's final message. Markdown marks are dropped | The ship's next message replaces it; a tail of big tool results holds no message, and then the line stays |
| Background work a ship waits on, on its chip | `Stop` saves its `background_tasks`, which list each shell, agent or other task still running with its description | Its next turn starts, as when a finished task wakes it; that turn's `Stop` lists what still runs |
| A question hail | `Stop` reads the turn's final message: the text under a Questions heading, a numbered line ending in "?" in its last section, or a last paragraph ending in "?". The first time, the ship goes back to ask with a picker instead, so the hail shows only when it left the question in its text again | You send the session an order or your next prompt, answer a picker it opens, or dismiss it; it ends another turn on a question; or it exits. A turn that a background task or another session started leaves it open |
| A refused call, with the call and auto mode's reason | `Stop` reads the last tool call the turn made, in the order the session made them, from where the transcript stood at the turn's prompt, and its result; it counts only when that result starts with auto mode's denial, "Permission for this action was denied by the Claude Code auto mode classifier." The turn's reply becomes its report or question hail as any other turn's does. Such a turn never goes back for a question or a step, since the ship's next call would become the last one | You send the session an order or your next prompt, or dismiss it; it ends another turn on a refused call; or it exits. A turn that a background task or another session started leaves it open |
| A picker hail, with the text the session wrote before it, each question, its short label and its options | `PreToolUse` on `AskUserQuestion`. The text is the reply that went back to ask its question with a picker, if one did, then the text of the message the picker is in, read from the end of the session's transcript. Claude Code usually writes that message after the hook runs, so the bridge adds its text at its next refresh, a few seconds after the card shows. A background agent's picker shows none, and leaves that reply for the session's own picker | You send an answer or dismiss it on the bridge, it's answered or fails in the terminal (`PostToolUse`, `PostToolUseFailure`), your next prompt, but not a message typed while the turn runs, or the turn ends |
| A permission hail naming the tool and its command, file or URL | `PermissionRequest`; a `permission_prompt` `Notification` adds one only when no picker or permission hail is open | You allow, deny or dismiss it on the bridge, the tool runs or fails, the next prompt, or the turn ends; the same request asked again replaces it. An agent's prompt stays through its ship's prompts and turns, and clears at the end of a turn by which the agent has stopped |
| Answer buttons on a picker or permission hail | `wait-for-bridge-answer.py`, which waits on that exact request | As the hail; "Answer it in the terminal" shows instead when no hook waits on it, as for a permission hail added from a `Notification` |
| A release checklist below a mission's items | A ship that runs `agentfleet checklist '<link>'`, as when it puts a step on the release's checklist; it shows on the mission the ship was on when it pinned it, even after that ship leaves, or on the ship itself when it was on no mission | You press Dismiss, or a session runs `agentfleet checklist close '<link>'` once you say the release is out. Either clears that link for every ship |
| A step, with how to do it, what you should see after and the ships waiting on it | A session that runs `agentfleet step`, also while the bridge is off; `agentfleet step join` adds a ship | You press Done or Dismiss, a session closes it with `agentfleet step close`, or the last ship waiting on it leaves with `agentfleet step leave`. Reading it, your prompts, a ship's exit and a restart of the bridge leave it |
| A docking request, with "Open on GitHub", once its ship's turn ends and the last line of its description that starts with `Review:` says what review ran: not `Review: pending` (in any case), and not empty | `PostToolUse` on a `Bash` call that runs `gh pr create` as a command, at the start of a line or after `;`, `&`, `\|` or `(`, and prints a link. When the output kept no link, as with `\| tail -1`, the hook asks `gh pr view` for the open pull request of the command's `--head` branch in its `--repo`, if GitHub made it in the last 10 minutes. It asks from the folder of the last `cd` before `gh pr create` in the command, or else from the session's folder, so it finds a pull request a ship opened in another repo. A command that runs `gh pr create` more than once docks each pull request: the first links its output prints, as many as the command creates, or else the answer for each create. Its title and Review line come from GitHub within seconds, and the Review line again about once a minute; until it is filled in, the pull request shows only above its ship's messages | GitHub shows it merged or closed, checked about once a minute, or you dismiss it; a Review line that goes back to `pending` takes it off the list again |
| A worker request card, with Start and Decline | `agentfleet worker`, for a repo outside the mission's or past four running workers | You press Start or Decline, or the bridge fails to start it, which the lead hears |
| A "Starting in api" chip under a mission | Start in Add a ship | The session joins the mission, or you press Dismiss |
| A mission in the strip | New mission, or `agentfleet mission` and `agentfleet mission join` | You press End mission, or Dismiss on one whose lead didn't start, or its lead runs `agentfleet mission end`; it moves under "Ended today" while none of its ships runs |
| "Ended today", last in the strip, with how many missions | A mission that ended today with a ship that stopped or exited, or an open one whose ships all stopped or exited today | The day ends, or you resume one of its ships, which opens the mission again. A mission whose lead didn't start never shows there. A background session on no mission that stopped today shows there too, as a mission of one, until the day ends or you resume it |
| "From the bridge" above a ship's order box, with the links of its pull requests that merged or closed | The check that finds a pull request merged or closed, for the session that opened it and for its mission's lead, each when a hook of theirs waits for orders | The ship takes it at its next tool call, or when its turn ends if it runs no more tools, after any order you typed; you press ×; or, when the session exits or an API error ends its turn first, it moves under the list as "Not taken" until you dismiss it |
| A check above a ship's order box, "Queued" or "Sending" | You press Done on a step the ship waits on, when a hook of the ship waits for orders | As a notice, after any notice; × puts the step back in the list |
| "From the bridge" with a step another session closed, and its reason | `agentfleet step close`, for each other ship waiting on the step whose hook waits for orders | As a notice |
| How a pull request stands, its size and its Review line | `gh pr view`, with its title and then about once a minute | Each check replaces it; a check that fails keeps the last answer |
| A page link above a ship's messages | `PostToolUse` on a Claude tool that creates or changes a page: `Artifact`, or an MCP tool ending in `publish_files`, `publish_version`, `edit_version` or `create_from_type`, whose result has the page's link, title and version. Only `https://claude.ai/` links show | Never; it shows while its ship is in the strip. A change moves the page to the front, also one whose result leaves out the title because others wrote part of the page |
| A report, as a reply card when it ends the turn after an order you sent from the bridge, or an update card when it ends a turn the bridge sent the ship to fix its pull request or once the Review line of a pull request it pushed to changes after its turn began | `Stop`: a final message with no question, or one that goes back to the ship because it leaves you a step; or `StopFailure`: the API error that ended the turn, as a report of its own. The ship's row keeps the first line of the bridge order it answers (`ships.bridge_order`) until a turn ends with the ship idle | You press "Got it" on a reply, leave its mission after opening it, or send the ship a prompt, which reads all its reports; an order you sent after it arrived reaches the ship; or the pull request it names (by link, `repo#N` or `#N`) merges or closes. When the session exits it stays unread: under its mission, or "Ended today", while that shows, and back in the list if you resume the session. An API error also leaves when its ship starts another turn, whoever starts it: you, a background task, another session or the bridge. The fleet log keeps it, and the ship's other reports stay |

## Steps only you can do wait for you

A session files a step when its work needs something it can't do itself: revoke a key, change a setting in an admin page, sign in somewhere. A question or an approval stays a hail, and a pull request to review stays a docking request. One step can wait for several ships, from any repo, so a sign-in four sessions need is one card.

```
agentfleet step 'Revoke the test API key' --how 'In the dashboard, open `Developers`' --check 'The key is listed as revoked'
agentfleet step 'Sign in to the deploy tool' --how 'Run `deploy login`' --check 'It prints your name' --machine
agentfleet steps
agentfleet step join 12
agentfleet step leave 12 'The tests no longer need the key'
agentfleet step leave 14 'Same as 12'
agentfleet step close 15 'The key expired by itself'
```

| You or a session | What you see after |
|---|---|
| A session files a step whose title waits for a release, like 'After the release: delete the old secret' | `agentfleet step` refuses it: a step that waits for a release goes on that release's checklist, since you can't do it before the release ships |
| A session files a step | It waits on its ship's mission, at its repo, or "on this machine" with `--machine`. Once no running ship waits on it, it moves to "Your steps", first in the strip. The session gets its number, every other open step on this machine, and how to join one and leave its own as the same |
| A session runs `agentfleet steps` | Every open step on this machine, by repo and then "This machine", with how to do it, what to see after and the ships waiting on it; a ship that left shows "(left)" |
| A session joins a step, with `agentfleet step join 12` or by filing a title already open at the same place | Its ship joins the step's waiting ships, and filing also gives the step its text. The step keeps its place and age |
| A session leaves a step with `agentfleet step leave 12 'why'` | Its ship is off the step. When it was the last one, the step closes with that reason |
| A ship waiting on a step exits | The step stays, and its card shows that ship struck through, "(left)" |
| A session ends its turn with a step in its reply, didn't run the command in that turn, waits on no step and auto mode didn't refuse the turn's last call | The ship goes back once to file it, and the briefing page still shows the reply. A ship with nothing to file says so |
| You look at a step | Its number shows on its row, as "Step 12 · checkout at api", and on its page, so the number a session names in a report is the one you see; searching the number finds its mission |
| You open a step | How to do it, what you should see after, the ships waiting on it, and which of them will check: each whose hook takes orders from the bridge, with why the others won't. Each command in backticks and each address has a Copy button, which copies exactly the text shown. An address that could read as another site, for example through a lookalike letter, shows as the browser opens it |
| You press Done | The step leaves the list, and each waiting ship that takes orders gets one to check it: at once, or "Queued" until its next tool call or the end of its turn. The checks wait in the fleet log, so a restart of the bridge keeps them |
| A ship checks and it isn't right | The ship files the step again with what it found, which is a new step; the other ships' checks still go |
| A ship files or joins the step again before it took its check or notice | It no longer gets it |
| You press Dismiss | The step leaves the list for good: no ship hears of it, and a session that files or joins it again is told when you dismissed it |
| You press Undo, or × on a queued check | The step is back in its place, and no ship gets a check unless it has just taken it. When a ship has filed it again since, the old step stays done and the ships whose check you took back wait on the newer one |
| A session closes a step with a reason | The step leaves the list, and the session is told to say so in its reply and which waiting ships can't take orders, so nobody tells them. Each other waiting ship that takes orders gets "From the bridge" with the step and the reason, to check for itself and carry on |

Done is an order like any other, so it approves nothing, and a check leaves the ship's question, reports and last orders as they are. A ship that can't take orders when you press Done or a session closes the step, because it left or runs in an editor, is never told. If a ship leaves, or an API error ends its turn, before it takes its check or notice, "Not taken by checkout" shows under the list. Dismiss, for a ship that left or a notice, drops it and the step stays done; Take back, for a check whose ship is still there, puts the step back as × does.

## The conversation shows what was said

It opens at the latest message, or at the first line of a finished reply that is taller than the pane. Scrolling up loads earlier messages, and new ones appear within about two seconds without moving you if you have scrolled up.

| You see | It is |
|---|---|
| A filled block | A prompt or slash command you typed, including one sent while the ship worked, or an order from the bridge |
| Formatted text | A reply: the message that ended a turn, or the text that led to a picker |
| Small gray text | A note the ship wrote between tool calls |
| "14 steps" | That many tool calls; their input and output are not shown |
| A filled block under a gray question | Your answer to a picker, given here or in the terminal |
| Small pictures in a filled block | The screenshots you sent with that order or answer from the bridge, or with a new mission. Click one to see it as wide as the conversation, and again to shrink it. Once the computer restarts and empties the temp folder, each reads "Screenshot no longer saved" |
| "A background task finished", "Another session sent a message", "The bridge said a pull request merged or closed" | What started the turn when it wasn't you, or a notice the ship got between tool calls |

The text comes from the session's transcript, which Claude Code keeps under `~/.claude/projects/`. When the bridge can't find or read it, the conversation shows the ship's last report instead. A record in a form it doesn't know is left out.

## Answering from the bridge

- **A picker** shows the text the session wrote before it, folded behind Show more when long, then each question with its options and what each means; "(pick any)" marks a multi-select question. In the ship's conversation that text is the reply just above, so the card there leaves it out. Type in the box under a question to give your own answer, or to ask something back: for a single-choice question it replaces the option you picked, for a multi-select one it joins them. A screenshot pasted or dropped there goes with that answer. Enter sends, and Shift+Enter starts a new line. Send stays greyed out until every question has an answer, and what you typed stays while you look at other messages. The card says "Sent" until the ship takes the answer, then the mission's next hail, step or docking request opens. The session gets your answer as if you had picked it in the terminal.
- **A permission prompt** shows the session's description and the tool's full input: a `Bash` command in full with any other settings under it (such as `run_in_background`), any other tool's input as JSON. Characters that are invisible, look like a space or reorder the text around them show as their code, such as `\u{202e}`. Allow runs it once; Deny tells the session "The user denied this on the bridge." Neither changes the session's permission rules.
- **Dismiss** takes a hail, a step or a pull request off the bridge without answering it. A picker or permission prompt stays open in the terminal, and its waiting hook stops, so after Undo you answer it there; a pull request stays open on GitHub.
- **The terminal still works.** The prompt is on screen there the whole time; answering it there clears the hail and stops the waiting hook.
- **"This was already answered, or the ship stopped waiting for it"** shows when you answer a prompt that was answered in the terminal a moment before, or whose hook stopped. A prompt that a second process also asks about loses its buttons the same way.

## Sending orders

The box at the bottom of the reader sends orders to the ship you are looking at: the ship of the card on top, the one whose conversation is open, or the lead of the mission shown. It is hidden while a picker or a permission prompt is open in the reader, since those have their own buttons. An order sent while a card is open starts with what the card shows, since the ship may have written it long before: `About step 12, "Revoke the test API key":`, `About your pull request <link>:`, `About the call auto mode refused, "Bash: git push -u origin refunds":`, or the title of its report or question as its row shows it, as in `About your report "Refunds now round to the cent.":`. An order sent from the ship's conversation, or with no card open, goes as you typed it. One sent on a step goes to a ship of the mission you opened it from if one waits on the step, else to the session that wrote the step's text, else to any waiting ship that takes orders. Enter sends, and Shift+Enter starts a new line. What you type stays in this browser for each ship, the same in every tab and after a reload.

| You see | It means |
|---|---|
| "Orders for checkout" | The ship is between turns. It takes the order within about a second, goes under way and shows the order as its last |
| "Orders for checkout, at its next tool call" | The ship is working, or waits on your answer. Orders wait above the box, marked "Queued", and go one at a time in the order you sent them: after the ship's next tool call, as a message typed in its terminal would, or when its turn ends if it runs no more tools. A tool call of one of its subagents doesn't count |
| × on a queued order | It goes back in the box, unless the ship has just taken it |
| "From the bridge" above the box | A pull request of this ship merged or closed, and the bridge tells the ship at its next tool call, or when its turn ends. × drops it, and the ship isn't told |
| "Reply in the terminal" | No hook of this ship waits for orders: it doesn't run in a terminal, or it was open when `setup` registered `wait-for-bridge-orders.py` and has had no prompt since. The box comes back after your next prompt there, and text you had typed shows above this line until then |

- **An order is work, never your approval.** The session reads it as an order typed on the bridge that approves nothing, and Claude Code labels it the same way. So before something that needs your yes, such as deleting a folder, the ship hails you with a picker, also when your order was only "yes".
- **An order clears what it answers:** the ship's question, its refused call and the reports that were there when you sent it. A report that arrives while the order waits stays unread.
- **The bridge sends a ship back to fix its pull request** when GitHub shows a check failed on its latest commit, once every check of that commit has finished, or a conflict with its base branch. The notice, at the ship's next tool call or waking it if it's idle, names the link, the commit and the failed checks, and asks it to fix them and push, or to say in its report when the failure isn't from the code; a conflict asks it to merge the latest base branch in, never rebase. It goes once per commit, and at most 3 times without a commit whose checks all pass; after that the pull request counts in the tab title as waiting on you. A conflict goes once, and again only after GitHub found the branch mergeable. Both in one check make one notice. It waits in the ship's box like a merge notice, where × drops it, and a restart never sends it twice. A ship that left or doesn't take orders from the bridge isn't told, and none goes while an API error that ended the ship's last turn is open, so it doesn't wake the ship into the same error; resuming the session lets it go. The report that ends the turn it reached shows as "Update to PR 42 after its checks failed: lint", or "after it conflicted with main", whether or not the ship pushed.
- **The bridge tells a ship when its pull request merges or closes.** One notice lists every link since the ship was last told, merged apart from closed. It says nobody typed it, and asks the ship to do its steps for a merge, or for a close to ask you why unless it closed the pull request itself. Unlike an order, it leaves the ship's question, reports and last order as they are, and it waits through a restart of the bridge. A mission's lead gets a line for each pull request of its ships, naming the ship, which asks it to update its plan and leave the cleanup to that ship, and each of its notices ends by asking it to run `agentfleet mission end` once the mission's work is done.
- **Esc ends a turn too.** When you interrupt a ship in the terminal, its next queued order starts within about five seconds. Take it back first if you don't want that.
- **An order that can't run any more shows under the list** as "Not taken by checkout". That happens when its session exits or you clear it, when `claude agents` leaves the session out even once while it runs, and when an API error, such as a usage limit, ends the turn it waited for. It never runs by itself after that, also when you resume the session. "Take back" puts it in the ship's box; once the ship is gone the button is "Dismiss".
- **A question left in a reply comes back as a picker.** When a turn would end on one, the ship is told to ask it again with `AskUserQuestion`, and stays under way until it does, unless auto mode refused the turn's last call: then the reply shows as a question hail beside the refused call's card. A ship that finds no question in its reply says so, and the briefing page shows that reply with what it added.

## Restarting the bridge keeps ships in reach

The hooks keep asking while the bridge is down, so a picker, a permission prompt and the order box work again within seconds of the next start, once the tab it opens has paired your browser. Reload a tab that was open before the restart: it keeps running the page it loaded, which can be older than the bridge now serving it. Orders the bridge still held go back in their ships' boxes on a page that is open at the restart, with a note that the ship may have taken one just before; without an open page they are gone. Notices are kept in the fleet log, so they wait for their ships; a pull request that merged while the bridge was off is noticed at the next start.

## Known limits

- **An order to a ship can't be taken back once it has it.** Stop it in the terminal.
- **An order and a prompt you typed ahead in the terminal can land in the same turn,** when both wait for the same turn to end. The ship reads both.
- **Only sessions in a terminal take orders and get a question or a step sent back.** In an editor or the desktop app the box says "Reply in the terminal", and both stay in the text. Those sessions can still file steps.
- **A text question in another form is a report,** for example one in the middle of the message or one whose last paragraph has no "?" at its end, and it isn't sent back.
- **Codex sessions don't show and can't file steps.** Ships come from `claude agents`, and only Claude Code runs the hooks and gives a command its session's id.
- **A session started before `setup` registered `fleet-log.py`** shows as a ship that is only under way or standing by; its conversation works.
- **A prefixed command isn't recognized as creating a PR,** for example `timeout 30 gh pr create`.
- **A bare `#N` in a report counts as the ship's pull request with that number,** whichever repo was meant, so the report is read when that one merges.
- **A step is noticed in a reply only when its wording is clear,** such as "Your steps:" over something to revoke, or a command to type after "!". Others stay in the report.
- **Two repos whose folders have the same name are one repo,** so a step with the same title in both is one step, with the text of the last one filed.
- **A command run together with others can need your approval,** for example `agentfleet steps; echo "$?"`. By itself it never does.
- **A pull request leaves the list with its ship,** unless the ship is on a mission that still shows or is under "Ended today", as a background session on no mission is on the day it stops: then it stays there until it merges or closes. It comes back if you resume the session, and so do the ship's pages. So do a ship's unread reports.
- **A ship is told about its pull request only if a hook of it waits for orders when the bridge sees it merge or close.** A session that has exited, or runs in an editor, isn't told, also once you resume it or a hook starts later. Only the session that opened the pull request is told, and the lead of its mission.
- **Only pages made with Claude's own tools show above a ship's messages,** not a file it wrote or a page it put on another site.
- **A command that opens a pull request without printing its link, and without `--head`,** is looked up on the branch checked out in the session's folder, so one opened from another folder is missed.
- **Allowing a command in the terminal leaves its hail until the command finishes.** A click on the bridge in that time changes nothing.
- **Denying a background agent's prompt in the terminal leaves its hail** until the agent stops and its ship's next turn ends.
- **Pressing Esc while a background task runs** leaves the ship under way until the task or its next turn ends.
- **Pressing Esc to send a message you typed while the ship worked** leaves the hail you rejected on the bridge until the new turn's first tool call finishes, or the turn ends.
- **Denying in the terminal, or pressing Esc,** leaves the hail until your next prompt or the turn ends.
- **Closing the tab leaves the reports you opened unread,** since only going to another mission marks them.
- **Undo can bring back a hail you have since answered in the terminal.** It clears with your next prompt, or you dismiss it again.
- **A `claude -p` run that hits a permission prompt can wait while the bridge runs,** until you answer it on the bridge or the bridge marks its ship gone. With no bridge it is denied at once.
- **A lead started from the bridge needs its first repo opened in Claude Code once,** in a terminal, since `claude --bg` won't start in a folder you never trusted.
- **The pairing link doesn't stop everything:** see `docs/architecture.md` for what it leaves open.

## Checking a change

`uvx --with playwright pytest tests -q` runs `tests/test_bridge.py`, which pipes hook events into `hooks/fleet-log.py`, writes transcripts, runs the two hooks that wait for you and calls the bridge's HTTP API for each row above. With `playwright` and its headless Chromium installed (`uvx --with playwright playwright install --only-shell chromium`) it also opens the page and clicks through it, with no browser window; without `playwright` those tests are skipped. To look at a change yourself, run `BROWSER=true AGENTFLEET_HOME=<scratch dir> python3 bridge/serve.py --port 1702` and open the link it prints; without `BROWSER=true` it opens the link in your own browser, which uses up the code and leaves a tab there. It lists your running sessions and reads their transcripts; add `CLAUDE_HOME=<scratch dir>` to leave those out. A waiting hook asks port 1701 unless the session runs with `AGENTFLEET_BRIDGE_PORT=1702`.
