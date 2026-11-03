export const history = {
  navigate: (to: string) => {
    window.location.href = to; // Fallback redirect
  },
};
