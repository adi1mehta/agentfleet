"""What the real `claude` (2.1.358), `codex` (0.154.0), `gh` and `gstack-post` accept, copied from their `--help`, so the tests' stand-ins refuse the rest.

An option's value is required in <>, optional in [], and repeats when it ends in "...".
"""
import re
import sys

CLAUDE = """
--add-dir <directories...>
--agent <agent>
--agents <json-or-file>
--allow-account-switch
--allow-dangerously-skip-permissions
--allowedTools, --allowed-tools <tools...>
--append-system-prompt <prompt>
--autocompact <auto|tokens>
--ax-screen-reader
--bg, --background
--bare
--betas <betas...>
--brief
--chrome
--cloud [description|session_id|url]
-c, --continue
--dangerously-skip-permissions
-d, --debug [filter]
--debug-file <path>
--desktop
--disable-slash-commands
--disallowedTools, --disallowed-tools <tools...>
--effort <level>
--environment <environment_id>
--exclude-dynamic-system-prompt-sections
--fallback-model <model>
--file <specs...>
--fork-session
--forward-subagent-text
--from-pr [value]
-h, --help
--ide
--include-hook-events
--include-partial-messages
--input-format <format>
--json-schema <schema>
--max-budget-usd <amount>
--mcp-config <configs...>
--model <model>
-n, --name <name>
--no-chrome
--no-session-persistence
--output-format <format>
--permission-mode <mode>
--permission-prompts <target>
--plugin-dir <path>
--plugin-url <url>
-p, --print
--prompt-suggestions [value]
--remote-control [name]
--remote-control-session-name-prefix <prefix>
--replay-user-messages
--restricted
-r, --resume [value]
--safe-mode
--session-id <uuid>
--setting-sources <sources>
--settings <file-or-json>
--strict-mcp-config
--system-prompt <prompt>
--system-prompt-snapshot <on|off>
--teleport [session]
--tmux
--tools <tools...>
--verbose
-v, --version
-w, --worktree [name]
"""
CLAUDE_AGENTS = """
--add-dir <directory>
--agent <agent>
--all
--allow-dangerously-skip-permissions
--cwd <path>
--dangerously-skip-permissions
--effort <level>
-h, --help
--json
--mcp-config <config>
--model <model>
--permission-mode <mode>
--plugin-dir <path>
--restricted
--setting-sources <sources>
--settings <file-or-json>
--strict-mcp-config
"""
CLAUDE_OUTPUT_FORMATS = ("text", "json", "stream-json")
GH_PR_VIEW = """
-c, --comments
-q, --jq <expression>
--json <fields>
-t, --template <string>
-w, --web
--help
-R, --repo <[HOST/]OWNER/REPO>
"""
GH_PR_LIST = """
--app <string>
-a, --assignee <string>
-A, --author <string>
-B, --base <string>
-d, --draft
-H, --head <string>
-q, --jq <expression>
--json <fields>
-l, --label <strings>
-L, --limit <int>
-S, --search <query>
-s, --state <string>
-t, --template <string>
-w, --web
--help
-R, --repo <[HOST/]OWNER/REPO>
"""
GH_PR_STATES = ("open", "closed", "merged", "all")
GH_PR_FIELDS = """
additions assignees author autoMergeRequest baseRefName baseRefOid body changedFiles closed closedAt closingIssuesReferences comments commits
createdAt deletions files fullDatabaseId headRefName headRefOid headRepository headRepositoryOwner id isCrossRepository isDraft labels
latestReviews maintainerCanModify mergeCommit mergeStateStatus mergeable mergedAt mergedBy milestone number potentialMergeCommit projectCards
projectItems reactionGroups reviewDecision reviewRequests reviews state statusCheckRollup title updatedAt url
""".split()


def read_options(usage):
    """Each spelling of an option, with its usage line and what follows it: "", "<", "[" or "<...>"."""
    options = {}
    for line in usage.split("\n"):
        value = line.partition(" <")[1] or line.partition(" [")[1]
        kind = value.strip() + ("...>" if line.endswith("...>") else "")
        options.update({name: (line, kind) for name in re.findall(r"(?:^|, )(--?[\w-]+)", line)})
    return options


def parse_claude_options(args, usage):
    options, operands, args = read_options(usage), [], list(args)
    while args:
        arg = args.pop(0)
        if arg == "--":
            return operands + args
        if not arg.startswith("-") or arg == "-":
            operands.append(arg)
            continue
        name, equals, value = arg.partition("=")
        line, kind = options.get(name, ("", ""))
        if not line and options.get(arg[:2], ("", ""))[0]:
            name, value = arg[:2], arg[2:]
            line, kind = options[name]
            if not kind:
                args.insert(0, f"-{value}")
                continue
            equals = "="
        if not line or (equals and not kind):
            sys.exit(f"error: unknown option '{arg}'")
        if kind.startswith("<") and not equals:
            if not args:
                sys.exit(f"error: option '{line}' argument missing")
            value = args.pop(0)
        elif kind == "[" and not equals and args and not args[0].startswith("-"):
            args.pop(0)
        while kind == "<...>" and not equals and args and not args[0].startswith("-"):
            args.pop(0)
        if name == "--output-format" and value not in CLAUDE_OUTPUT_FORMATS:
            sys.exit(f"error: option '{line}' argument '{value}' is invalid. Allowed choices are {', '.join(CLAUDE_OUTPUT_FORMATS)}.")
    return operands


def check_claude_arguments(args):
    if args[:1] == ["agents"]:
        extra = parse_claude_options(args[1:], CLAUDE_AGENTS)
        if extra:
            sys.exit(f"error: too many arguments for 'agents'. Expected 0 arguments but got {len(extra)}.")
    elif args[:1] == ["stop"]:
        if not args[1:] or args[1].startswith("-"):
            sys.exit((f"unknown option '{args[1]}'\n" if args[1:] else "") + "Usage: claude stop <id>")
    elif args[:1] == ["auth"]:
        if args[1:] != ["status", "--json"]:
            sys.exit("The stand-in for claude auth only does status --json.")
    else:
        parse_claude_options(args, CLAUDE)
        if {"-p", "--print"} & set(args) and "stream-json" in args and "--verbose" not in args:
            sys.exit("Error: When using --print, --output-format=stream-json requires --verbose")
        if not {"-p", "--print", "--bg", "--background"} & set(args):
            sys.exit("The stand-in for claude only stands in for agents, stop, --bg and -p.")


def refuse_codex_request(message, initialized):
    """Why `codex app-server` refuses a request, or None."""
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        return None if {"name", "version"} <= set(params.get("clientInfo", {})) else "Invalid request: missing field `clientInfo`"
    if not initialized:
        return "Not initialized"
    return None if method == "account/rateLimits/read" else f"Invalid request: unknown variant `{method}`"


def read_looked_up_ids(args):
    """The ids in `gh api graphql -f query=... -f ids[]=...`, the one call to `gh api` the stand-in does; GitHub looks up at most 100 at once."""
    fields = [value.partition("=") for flag, value in zip(args[2::2], args[3::2]) if flag == "-f"]
    ids = [value for name, _, value in fields if name == "ids[]"]
    if len(args) % 2 or len(fields) != len(args) // 2 - 1 or [name for name, _, _ in fields].count("query") != 1 or not 0 < len(ids) <= 100:
        sys.exit("The stand-in for gh api only looks up 1 to 100 ids with graphql.")
    return ids


def check_gh_repo_list(args):
    """The one REST call the stand-in does: every page of `gh api user/repos`, as one array of pages."""
    options = sorted(arg for arg in args[1:] if arg.startswith("-"))
    if "--slurp" in options and "--paginate" not in options:
        sys.exit("`--paginate` required when passing `--slurp`")
    if unknown := [option for option in options if option not in ("--paginate", "--slurp")]:
        sys.exit(f"unknown flag: {unknown[0]}")
    if options != ["--paginate", "--slurp"] or [arg for arg in args[1:] if not arg.startswith("-")] != ["user/repos?per_page=100"]:
        sys.exit("The stand-in for gh api only lists every page of user/repos, with --paginate and --slurp.")


def read_gh_clone(args):
    """The repo and folder of `gh repo clone <owner/name> <folder>`."""
    if unknown := next((arg for arg in args[2:] if arg.startswith("-")), None):
        sys.exit(f"unknown flag: {unknown}")
    if not args[2:]:
        sys.exit("cannot clone: repository argument required")
    if len(args) != 4:
        sys.exit("The stand-in for gh repo clone takes a repo and a folder.")
    return args[2:]


def check_gh_arguments(args):
    if args[:1] != ["pr"]:
        sys.exit(f'unknown command "{"".join(args[:1])}" for "gh"')
    if args[1:2] not in (["view"], ["list"]):
        sys.exit(f'unknown command "{"".join(args[1:2])}" for "gh pr", or one the stand-in for gh doesn\'t do')
    lists = args[1] == "list"
    options, operands, given, args = read_options(GH_PR_LIST if lists else GH_PR_VIEW), [], {}, args[2:]
    while args:
        arg = args.pop(0)
        if arg == "--":
            operands += args
            break
        if not arg.startswith("-") or arg == "-":
            operands.append(arg)
            continue
        name, equals, value = arg.partition("=")
        if not arg.startswith("--"):
            name, equals, value = arg[:2], arg[2:], arg[2:].removeprefix("=")
        if name not in options:
            sys.exit(f"unknown flag: {name}" if arg.startswith("--") else f"unknown shorthand flag: '{name[1:]}' in {arg}")
        line, kind = options[name]
        if kind and not equals:
            if not args:
                sys.exit(f"flag needs an argument: {name}")
            value = args.pop(0)
        elif not kind and equals and value not in ("true", "false"):
            sys.exit(f'invalid argument "{value}" for "{line}" flag: must be true or false')
        given[re.search(r"--(\w+)", line)[1]] = value
    if lists and operands:
        sys.exit(f'unknown argument "{operands[0]}"')
    if lists and not re.fullmatch(r"[1-9]\d*", given.get("limit", "30")):
        sys.exit(f"invalid value for --limit: {given['limit']}")
    if lists and given.get("state", "open") not in GH_PR_STATES:
        sys.exit(f'invalid argument "{given["state"]}" for "-s, --state" flag: valid values are {{{"|".join(GH_PR_STATES)}}}')
    if len(operands) > 1:
        sys.exit(f"accepts at most 1 arg(s), received {len(operands)}")
    unknown = [field for field in given.get("json", "").split(",") if field and field not in GH_PR_FIELDS]
    if unknown:
        sys.exit(f'Unknown JSON field: "{unknown[0]}"')
    for name in ("jq", "template"):
        if name in given and "json" not in given:
            sys.exit(f"cannot use `--{name}` without specifying `--json`")
    if "web" in given and "json" in given:
        sys.exit("cannot use `--web` with `--json`")
    if "repo" in given and not operands and not lists:
        sys.exit("argument required when using the --repo flag")


def check_gstack_post_arguments(args):
    if args[:1] != ["pr-create"]:
        sys.exit("The stand-in for gstack-post only does pr-create.")
    given, args = {}, args[1:]
    while args:
        arg = args.pop(0)
        name, equals, value = arg.partition("=")
        if arg == "--draft":
            continue
        if name not in ("--base", "--head", "--title-file", "--body-file", "--host", "--repo-visibility", "--confirm"):
            return f'unknown option "{arg}"' if arg.startswith("-") else f'unexpected argument "{arg}"'
        value = value if equals else args.pop(0) if args else ""
        if not value or name in given:
            return f"{name} given twice" if value else f"{name} needs a value"
        given[name] = value
    if "--base" not in given:
        return "pr-create needs --base <branch>"
    return next((f"pr-create needs {name}" for name in ("--title-file", "--body-file") if name not in given), None)
