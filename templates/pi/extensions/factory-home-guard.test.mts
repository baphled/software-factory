// Specs for factory-home-guard.ts, run by `node --test "templates/pi/extensions/*.test.mts"`. Every guarded path is
// taken from the guard's own list at run time: an agent this guard watches could not have written one down.
import assert from "node:assert/strict";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { test } from "node:test";

const FIXTURE = "/factory-home-guard-fixture";
process.env.HOME = FIXTURE; // read before the guard loads: a path hard-coded for one user's home fails below
const { default: guard, NAMED_PATHS } = await import("./factory-home-guard.ts");
const PUBLISHER = ".local/share/software-factory/publisher";
type Block = { block?: boolean; reason?: string } | undefined;
let handler: (event: { toolName: string; input: unknown }, ctx: object) => Promise<Block> = async () => undefined;
guard({ on: (_: "tool_call", got: typeof handler) => void (handler = got) } as never); // of Pi's API, only `on` is used
/** What the guard answers to one tool call, as Pi runs it: a block, or undefined (allowed). */
const answer = (tool: string, input: unknown) => handler({ toolName: tool, input }, {});

test("every path in the guard's own list, named by any tool, is blocked and the reason names it", async () => {
	assert.equal(NAMED_PATHS.length, 6);
	for (const path of NAMED_PATHS) {
		const got = [await answer("read", { path: `/project/${path}/x` }), await answer("bash", { command: `ls ${path}` })];
		assert.deepEqual(got.map((g) => [g?.block, g?.reason?.includes(`"${path}"`)]), [[true, true], [true, true]], path);
	}
});

test("a .pem or .key file under a runtime home is blocked, wherever it sits; elsewhere it is not", async () => {
	const runtimeHome = dirname(NAMED_PATHS[0]); // the runtime home the keys folder sits in
	for (const [path, blocked] of [[join(runtimeHome, "certs", "test.key"), true], [join(runtimeHome, "signing", "a.pem"), true],
		["/project/keys/a.pem", false], ["/project/certs/test.key", false], ["/project/README.md", false]]) {
		assert.equal((await answer("read", { path }))?.block === true, blocked, path);
	}
});

test("the publisher service home is blocked under the user's home and in its ~/ form, and nothing else is absolute", () => {
	assert.equal(homedir(), FIXTURE, "the fixture home is in force");
	assert.deepEqual(NAMED_PATHS.filter((path) => path.startsWith("/")), [resolve(homedir(), PUBLISHER)]);
	assert.ok(NAMED_PATHS.includes("~/" + PUBLISHER));
});

test("FACTORY_HOME_ACCESS=owner-session turns the guard off; any other value leaves it on", async () => {
	const saved = process.env.FACTORY_HOME_ACCESS, call = () => answer("read", { path: NAMED_PATHS[0] });
	process.env.FACTORY_HOME_ACCESS = "owner-session";
	assert.equal(await call(), undefined);
	process.env.FACTORY_HOME_ACCESS = "session";
	assert.equal((await call())?.block, true);
	if (saved === undefined) delete process.env.FACTORY_HOME_ACCESS; else process.env.FACTORY_HOME_ACCESS = saved;
});
