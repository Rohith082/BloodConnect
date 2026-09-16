document.addEventListener("DOMContentLoaded", function () {

    const yes = document.getElementById("yes");
    const no = document.getElementById("no");
    const dateDiv = document.getElementById("dateDiv");
    const dateInput = document.getElementById("lastDonationDate");

    // Only run this code if these elements exist
    if (yes && no && dateDiv && dateInput) {

        yes.addEventListener("change", function () {
            dateDiv.style.display = "block";
            dateInput.required = true;
        });

        no.addEventListener("change", function () {
            dateDiv.style.display = "none";
            dateInput.required = false;
            dateInput.value = "";
        });

    }

});