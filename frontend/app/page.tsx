export default function HomePage() {
  return (
    <div className="space-y-4">
      <h2 className="text-xl font-semibold">Command</h2>
      <p className="text-sm opacity-70">
        Phase 1 scaffold. Prompt input + run trigger land in sprint 3.
      </p>
      <ul className="text-sm space-y-1">
        <li>
          <a className="underline" href="/pipeline">→ Pipeline view</a>
        </li>
        <li>
          <a className="underline" href="/agents">→ Agents status</a>
        </li>
        <li>
          <a className="underline" href="/memory">→ Memory browser</a>
        </li>
      </ul>
    </div>
  );
}
