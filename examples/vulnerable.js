// Sample vulnerable JavaScript module for PROGRAM 04 demonstration and testing.

var apiToken = "hardcoded-js-token-98765";

function RenderUserProfile(user, db, items) {
  // Security: XSS via innerHTML
  document.getElementById("profile").innerHTML = "<h2>" + user.name + "</h2>";

  // Logic: loose equality
  if (user.role == "admin") {
    console.log("Admin login detected");
  }

  // Security: SQL injection via template literal and Performance: query inside loop
  for (var i = 0; i < items.length; i++) {
    db.query(`SELECT * FROM orders WHERE item_id = ${items[i].id}`);
    document.querySelector(".status").textContent = "loading";
  }

  // Security: dynamic eval
  if (user.expression) {
    return eval(user.expression);
  }

  try {
    return JSON.parse(user.metadata);
  } catch (err) {
  }
}
