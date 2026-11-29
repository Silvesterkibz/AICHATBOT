// dashboard/state.js - values shared by all dashboard pages.
// They live in one object, so every file reads and changes the same values.

export const state = {
  me: null,                 // the signed-in user: { id, name, email, role, ... }
  currentPage: null,        // "overview", "tickets", "chatbot" or "staff"
  staffList: [],            // active staff, for the "Assign to" menu (admins only)
  newestKnownTicket: 0,     // the newest ticket id we have seen (for the "new request" message)
  lastActivity: Date.now()  // when this person last did something (for the idle warning)
};
