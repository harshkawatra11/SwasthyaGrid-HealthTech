# 10. Demo script (about four minutes)

At the default 60x clock the full loop fits in roughly four minutes.

1. `/command`: "Forty facilities across five districts. Ten are critical right now; the map and the matrix show where and why." Hover the Kota district and open its row in the league table.
2. Topbar voice button, `/voice`: ask "Kota mein abhi kya haal hai?" Point out the orb colour change, the streamed Hinglish answer, the "Checking Kota district data" trace and the fact card.
3. `/register`: scan a photo of a register page, change one cell, and confirm. Then hold the microphone, say "ORS ke 40 sachet aaye, 25 diye", and confirm by voice.
4. Back on `/voice`, ask "Which district needs attention first, and why?" in English, then interrupt mid-answer by speaking. The orb and the audio stop.
5. `/recommendations`: point out the "Prism: send first" label, then approve the critical ARV replenishment for the Kota facility. A toast appears and a shipment chip shows up.
6. `/supply`: the new shipment is `loading` at DDW Kota and then leaves. Other trucks move across the state and delayed shipments are orange.
7. Open the tracking page: ETA countdown, stepper, driver and reefer temperature.
8. Back on voice: "ARV Kota ki PHC tak kab pahunchegi?" returns the live ETA.
9. Raise the sim clock chip to 120x until the shipment is `arrived`.
10. CRM at `http://127.0.0.1:3001`, logged in as that PHC (or as `phc-rural-14` for the pre-arrived scenario shipment): open "Incoming deliveries" and confirm receipt.
11. Dashboard: a live toast reports the risk improving from Critical, and the KPIs and map update without a reload. Close on the AI briefing card.

The CRM step needs a CRM login for the receiving facility. See [Known limitations](../README.md#known-limitations) for which logins exist.
