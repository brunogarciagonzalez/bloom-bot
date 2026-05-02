// Constants shared between interactions.ts (button dispatch) and the
// renderers that produce the buttons. Lives in its own module to avoid
// a render -> interactions -> commands import cycle.
export const STOP_BUTTON_ID = 'captions:stop';
