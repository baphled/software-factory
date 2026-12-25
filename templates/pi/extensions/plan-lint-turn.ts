/**
 * plan-lint-turn: lints each plan file a turn writes, so the plan lint's verdict comes back in the write's own result
 * (PLAN-SF-061). `pipeline/pi-review.sh --turn` loads it through Pi's `-e`; it is not bundled.
 *
 * On each `tool_result` of `write` or `edit` without the error flag, a file whose base name is `PLAN-<id>-r<N>-<label>.md`
 * has `python3 -I <this checkout>/pipeline/plan_lint.py -- PLAN CWD` run on it, with no shell; one text block is added
 * last: the lint's faults, its clean line, or a not-run block that never passes for clean. A lint that did not finish
 * (a missing lint or python3, another exit, the limit, a cancel) is not shown as clean.
 */

import { spawn } from "node:child_process";
import { homedir } from "node:os";
import { basename, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

/** What a spec may change: the lint, and the limit in ms. */
export type Options = { lint?: string; limitMs?: number };

/** The lint, found beside the hook: Pi's loader gives `import.meta.url` as the file's own path. */
export const DEFAULT_LINT = fileURLToPath(new URL("../../../pipeline/plan_lint.py", import.meta.url));

const PLAN_FILE = /^PLAN-.+-r\d+-.+\.md$/;
const LIMIT_MS = 60_000;
const CUT = 300;
const NOTE = "plan_lint: note:", OK = "plan_lint: OK";
const FIX = "Fix every line above in one write of the whole file. " +
	"If you stop with a fault left, quote these lines in your reply.";
const QUOTE = "Do not call the plan clean. Quote this block in your reply.";

/** A lint line as the model reads it: control characters made spaces, cut at CUT characters. */
const shown = (line: string) => line.replace(/\p{Cc}/gu, " ").slice(0, CUT);
const lines = (text: string) => text.split("\n").filter(Boolean);

/** One lint run: what it printed, how it ended, and what stopped it if nothing ended it. */
type Run = { out: string[]; err: string[]; code: number | null; stopped: string | undefined };

/** Runs the lint with no shell, under the limit and the signal; when this resolves the child is gone. */
function runLint(lint: string, plan: string, cwd: string, limitMs: number, signal: AbortSignal | undefined): Promise<Run> {
	return new Promise((done) => {
		const child = spawn("python3", ["-I", lint, "--", plan, cwd], { cwd, stdio: ["ignore", "pipe", "pipe"] });
		let out = "", err = "", stopped: string | undefined;
		const stop = (why: string) => {
			stopped ??= why;
			child.kill("SIGKILL");
		};
		const onAbort = () => stop("cancelled");
		const timer = setTimeout(() => stop(`its ${limitMs / 1000} s limit`), limitMs);
		signal?.addEventListener("abort", onAbort, { once: true });
		if (signal?.aborted) {
			onAbort();
		}
		child.stdout?.setEncoding("utf8").on("data", (text: string) => (out += text));
		child.stderr?.setEncoding("utf8").on("data", (text: string) => (err += text));
		child.once("error", (error: Error & { code?: string }) => {
			stopped ??= error.code === "ENOENT" ? "no python3" : error.message;
		});
		child.once("close", () => {
			clearTimeout(timer);
			signal?.removeEventListener("abort", onAbort);
			done({ out: lines(out), err: lines(err), code: child.exitCode, stopped });
		});
	});
}

/** The block for one lint run: the faults, the clean line, or why the lint did not run. */
function verdict({ out, err, code, stopped }: Run): string {
	const notes = out.filter((line) => line.startsWith(NOTE)), faults = out.filter((line) => !line.startsWith(NOTE));
	const ok = out.find((line) => line.startsWith(OK));
	if (stopped === undefined && code === 1 && faults.length > 0) {
		return [`plan lint: ${faults.length} faults; the file is written but is not a valid plan yet`, ...faults, ...notes, FIX]
			.map(shown).join("\n");
	}
	if (stopped === undefined && code === 0 && ok !== undefined) {
		return ["plan lint: clean", ok, ...out.filter((line) => line !== ok)].map(shown).join("\n");
	}
	const why = stopped ?? (code === 1 ? "exit 1 with no fault line" : code === 0 ? "exit 0 with no plan_lint: OK line"
		: code === null ? "killed" : `exit ${code}`);
	return [`plan lint: not run (${why})`, ...[...out, ...err].slice(-5), QUOTE].map(shown).join("\n");
}

/** The hook, with a spec's lint and limit; `planLintTurn()` is what Pi loads through `-e`. */
export function planLintTurn({ lint = DEFAULT_LINT, limitMs = LIMIT_MS }: Options = {}) {
	return (pi: ExtensionAPI) => {
		pi.on("tool_result", async (event, ctx) => {
			const path = (event.input as { path?: unknown }).path;
			if ((event.toolName !== "write" && event.toolName !== "edit") || event.isError || typeof path !== "string") {
				return undefined;
			}
			const bare = path.replace(/^@/, "");
			const expanded = bare === "~" ? homedir() : bare.startsWith("~/") ? resolve(homedir(), bare.slice(2)) : bare;
			const plan = resolve(ctx.cwd, expanded);
			if (!PLAN_FILE.test(basename(plan))) {
				return undefined;
			}
			const run = await runLint(lint, plan, ctx.cwd, limitMs, ctx.signal);
			return { content: [...event.content, { type: "text", text: verdict(run) }] };
		});
	};
}

export default planLintTurn();
