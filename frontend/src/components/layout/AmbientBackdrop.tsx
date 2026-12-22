/**
 * Decorative ambient lighting rendered once behind every screen.
 * Purely visual: hidden from assistive technology, never interactive, and frozen when the
 * user prefers reduced motion (see global.css).
 */
export function AmbientBackdrop() {
  return (
    <div className="ambient" aria-hidden="true" data-testid="ambient-backdrop">
      <span className="ambient__light ambient__light--plum" />
      <span className="ambient__light ambient__light--lavender" />
      <span className="ambient__light ambient__light--mauve" />
      <span className="ambient__vignette" />
    </div>
  );
}
