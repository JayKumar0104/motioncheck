/** Phase 19: a component must call the same hooks each time it is drawn. The top bar called one after an early return, and the whole bar was gone as soon as a
 * file opened; tests that draw each state afresh cannot see that. This one reads every component and hook of the page (with the TypeScript parser that is there
 * for the type check) and names each call that is conditional: after a return, in a branch, in a loop, in a callback, behind && or ?. */
import ts from "typescript";
import { expect, it } from "vitest";

const files = import.meta.glob("../**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const isHook = (n: string) => /^use[A-Z]/.test(n);
const called = (c: ts.CallExpression): string | null => {
  const e = c.expression;
  return ts.isIdentifier(e) ? e.text : ts.isPropertyAccessExpression(e) && ts.isIdentifier(e.expression) && e.expression.text === "React" ? e.name.text : null;
};

export function conditionalHooks(name: string, text: string): string[] {
  const src = ts.createSourceFile(name, text, ts.ScriptTarget.ES2022, true, name.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const out: string[] = [];
  const at = (n: ts.Node) => `${name}:${src.getLineAndCharacterOfPosition(n.getStart()).line + 1}`;
  /** `left`: a return may have happened before this point */
  const body = (fn: ts.FunctionLikeDeclaration, owner: string) => {
    let left = false;
    const see = (n: ts.Node, cond: string | null): void => {
      if (ts.isFunctionLike(n)) return find(n); // a callback: its hooks, if any, are named by find()
      if (ts.isCallExpression(n)) {
        const h = called(n);
        if (h && isHook(h) && (cond || left)) out.push(`${at(n)} ${owner}: ${h} ${cond ?? "after a return"}`);
      }
      if (ts.isReturnStatement(n)) {
        ts.forEachChild(n, (c) => see(c, cond));
        left = true;
        return;
      }
      if (ts.isIfStatement(n)) {
        see(n.expression, cond);
        see(n.thenStatement, cond ?? "in a branch");
        if (n.elseStatement) see(n.elseStatement, cond ?? "in a branch");
        return;
      }
      if (ts.isConditionalExpression(n)) return see(n.condition, cond), see(n.whenTrue, cond ?? "behind ?"), see(n.whenFalse, cond ?? "behind ?");
      if (ts.isBinaryExpression(n) && [ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.BarBarToken, ts.SyntaxKind.QuestionQuestionToken].includes(n.operatorToken.kind)) return see(n.left, cond), see(n.right, cond ?? `behind ${n.operatorToken.getText()}`);
      if (ts.isIterationStatement(n, false) || ts.isSwitchStatement(n) || ts.isTryStatement(n)) return ts.forEachChild(n, (c) => see(c, cond ?? "in a loop, switch or try"));
      ts.forEachChild(n, (c) => see(c, cond));
    };
    if (fn.body) see(fn.body, null);
  };
  /** Functions by name: a component or a hook is followed from its start; in any other function a hook has no place at all. */
  const find = (n: ts.Node): void => {
    if (ts.isFunctionLike(n) && "body" in n && n.body) {
      const p = n.parent;
      const own = (n as ts.FunctionDeclaration).name ? (n as ts.FunctionDeclaration).name!.getText() : ts.isVariableDeclaration(p) ? p.name.getText() : ts.isCallExpression(p) && ts.isVariableDeclaration(p.parent) ? p.parent.name.getText() : "";
      if (/^[A-Z]/.test(own) || isHook(own)) return body(n as ts.FunctionLikeDeclaration, own);
      const stray = (c: ts.Node): void => {
        if (ts.isFunctionLike(c)) return find(c);
        if (ts.isCallExpression(c) && isHook(called(c) ?? "")) out.push(`${at(c)} ${own || "a callback"}: ${called(c)} outside a component`);
        ts.forEachChild(c, stray);
      };
      return stray(n.body);
    }
    ts.forEachChild(n, find);
  };
  find(src);
  return out;
}

it("sees the fault of the top bar, and its relatives", () => {
  const bad = (body: string) => conditionalHooks("x.tsx", `function Bar({ a }: { a: boolean }) {\n${body}\n  return null;\n}`).map((s) => s.replace(/^x\.tsx:\d+ /, ""));
  expect(bad("  const p = useStore((s) => s.p);\n  if (!p) return null;\n  const d = useStore(activeDoc);")).toEqual(["Bar: useStore after a return"]);
  expect(bad("  if (a) useEffect(() => undefined, []);")).toEqual(["Bar: useEffect in a branch"]);
  expect(bad("  const x = a && useMemo(() => 1, []);")).toEqual(["Bar: useMemo behind &&"]);
  expect(bad("  [1].map(() => useState(0));")).toEqual(["a callback: useState outside a component"]);
  expect(bad("  const p = useStore((s) => s.p);\n  useEffect(() => { if (p) return; p.x(); }, [p]);")).toEqual([]);
});
it("no component of the page calls a hook conditionally", () => {
  const all = Object.keys(files).filter((f) => !/\.test\.|\/test\/|\/dev\//.test(f));
  expect(all.length).toBeGreaterThan(60);
  expect(all.flatMap((f) => conditionalHooks(f.replace(/^\.\.\//, ""), files[f]))).toEqual([]);
});
