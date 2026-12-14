// Hide the skills field for employers on the register page
const role = document.getElementById("role");
const skills = document.getElementById("skills");
if (role && skills) {
  role.addEventListener("change", () => {
    skills.style.display = role.value === "employer" ? "none" : "block";
  });
}