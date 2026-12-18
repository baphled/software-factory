// Specs for live-checkout-guard.ts, run by `node --test "templates/pi/extensions/*.test.mts"`. The checkout is a fixture:
// a `factory` link in a temporary bin folder points two folders into it, as the installer's link does.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { after, test } from "node:test";

const home = realpathSync(mkdtempSync(join(tmpdir(), "live-checkout-guard-"))); // a real path: the link's is real too
process.env.HOME = home; // read before the guard loads: the command link is looked up under the fixture home
const { default: guard, liveCheckoutOf } = await import("./live-checkout-guard.ts");
type Block = { block?: boolean; reason?: string } | undefined;
let handler: (event: { toolName: string; input: unknown }, ctx: { cwd: string }) => Promise<Block> = async () => undefined;
guard({ on: (_: "tool_call", got: typeof handler) => void (handler = got) } as never); // of Pi's API, only `on` is used
after(() => rmSync(home, { recursive: true, force: true }));
/** What the guard answers to one tool call, as Pi runs it: a block, or undefined (allowed). */
const answer = (tool: string, path: unknown, cwd = "/") => handler({ toolName: tool, input: { path } }, { cwd });
/** A fixture checkout, `Projects/NAME`, with a `factory.sh` in its pipeline folder and a command link to it. */
function fixture(name: string, link: string) {
	const script = join(home, "Projects", name, "pipeline", "factory.sh"), bin = join(home, ".local", "bin");
	mkdirSync(dirname(script), { recursive: true });
	mkdirSync(bin, { recursive: true });
	writeFileSync(script, "");
	symlinkSync(script, join(bin, link));
	return dirname(dirname(script));
}
const live = fixture("software-factory", "factory");

const cases: [string, string, boolean][] = [
	[live + "/README.md", "/", true], ["README.md", live, true],
	["pipeline/x.py", live + "/stages", true], ["~/Projects/software-factory/AGENTS.md", "/", true],
	["@" + live + "/a", "/", true], [live, "/", true],
	[live + ".git/wt-x/README.md", "/", false], ["../software-factory.git/wt-x/a", live, false],
	["../x", live, false], [live + "-release/a", "/", false],
	["@~/Projects/software-factory/AGENTS.md", "/", true], ["../software-factory/x", live + ".git", true],
	[live + "/", "/", true], [home + "/elsewhere/jobs/a.md", "/", false],
];

test("the 14 old cases: absolute, relative, ~, @, the root itself, sibling names .git and -release, another folder", () => {
	for (const [path, cwd, blocked] of cases) {
		assert.equal(liveCheckoutOf(path, cwd) !== undefined, blocked, `${path} from ${cwd}`);
	}
});

test("the checkout is the one the command link names, not a hard-coded folder", () => {
	const other = fixture("elsewhere", "elsewhere-factory"), command = join(home, ".local", "bin", "elsewhere-factory");
	assert.equal(liveCheckoutOf(other + "/README.md", "/", command), other);
	assert.equal(liveCheckoutOf(live + "/README.md", "/", command), undefined, "not the one this link names");
	assert.equal(liveCheckoutOf(live + "/a", "/"), live, "the default link's");
});

test("no link, a broken link or a link to a script one folder deep names no checkout, so nothing is blocked", () => {
	const bin = join(home, ".local", "bin");
	symlinkSync(join(home, "no-such", "factory.sh"), join(bin, "broken")); // its target does not exist
	mkdirSync(join(home, "bin"));
	writeFileSync(join(home, "bin", "factory.sh"), "");
	symlinkSync(join(home, "bin", "factory.sh"), join(bin, "shallow"));
	for (const name of ["missing", "broken", "shallow"]) { // "missing": nothing is there
		assert.equal(liveCheckoutOf(live + "/README.md", "/", join(bin, name)), undefined, name);
	}
});

test("edit and write inside the live checkout are blocked and the reason names it; other tools are not checked", async () => {
	for (const tool of ["edit", "write"]) {
		const got = await answer(tool, "README.md", live);
		assert.deepEqual([got?.block, got?.reason?.includes(live)], [true, true], tool);
	}
	for (const tool of ["read", "bash", "grep"]) {
		assert.equal(await answer(tool, join(live, "README.md")), undefined, tool);
	}
	assert.equal(await answer("write", 42), undefined, "a path that is not a string");
});

test("LIVE_CHECKOUT_EDIT=owner-session turns the guard off; any other value leaves it on", async () => {
	const saved = process.env.LIVE_CHECKOUT_EDIT, call = () => answer("edit", "README.md", live);
	process.env.LIVE_CHECKOUT_EDIT = "owner-session";
	assert.equal(await call(), undefined);
	process.env.LIVE_CHECKOUT_EDIT = "session";
	assert.equal((await call())?.block, true);
	if (saved === undefined) delete process.env.LIVE_CHECKOUT_EDIT; else process.env.LIVE_CHECKOUT_EDIT = saved;
});
