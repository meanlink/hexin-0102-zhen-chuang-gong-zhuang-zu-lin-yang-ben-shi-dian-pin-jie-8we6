"""Quotation envelope, canonical contract and accepted pickup boundaries."""
from domain import rentals, seed
from runtime.errors import BusinessError
from tests.desk import DeskTest


class RentalTests(DeskTest):
    def test_two_device_quotes_remain_distinct(self):
        report = rentals.quote_history(self.conn,{"rental":"RENT-ASH"})
        self.assertEqual([entry["quote"] for entry in report["exposures"]],["QUOTE-ASH-OLD","QUOTE-ASH"])
        self.assertEqual(report["accepted"],{"quote":"QUOTE-ASH","event_ref":"OUT-ASH"})
        self.assertEqual([entry["contract"] for entry in report["exposures"]],[1,2])

    def test_offer_time_cannot_precede_request(self):
        draft = seed.quote_for("QUOTE-FIR",quote="QUOTE-FIR-V2",offered_at="10:00:00")
        with self.assertRaisesRegex(BusinessError,"follow the rental request"):
            rentals.expose(self.conn,draft)
        self.assertEqual(len(rentals.quote_history(self.conn,{"rental":"RENT-FIR"})["exposures"]),1)

    def test_checkout_closes_new_exposures(self):
        next_quote = seed.quote_for("QUOTE-ASH",quote="QUOTE-ASH-NEXT")
        with self.assertRaisesRegex(BusinessError,"closed after the handoff"):
            rentals.expose(self.conn,next_quote)
        history = rentals.quote_history(self.conn,{"rental":"RENT-ASH"})
        self.assertEqual(len(history["exposures"]),2)

    def test_stale_contract_claim_at_cutover_is_rejected(self):
        attempted = seed.quote_for("QUOTE-FIR",quote="QUOTE-FIR-V2",contract=1)
        with self.assertRaisesRegex(BusinessError,"effective version 2"):
            rentals.expose(self.conn,attempted)

    def test_rental_cancellation_closes_quote_creation(self):
        result = rentals.cancel_request(self.conn,{"rental":"RENT-FIR","canceled_at":seed.instant("11:10:00"),
                                                   "reason":"Crew picked up from the northern branch"})
        self.assertEqual(result["state"],"canceled")
        self.assertEqual(result["canceled_at"],result["request_at"]+2400)
        with self.assertRaisesRegex(BusinessError,"canceled request"):
            rentals.expose(self.conn,seed.quote_for("QUOTE-FIR",quote="QUOTE-FIR-NEW"))

    def test_cancellation_cannot_rewrite_historical_request(self):
        with self.assertRaisesRegex(BusinessError,"already recorded quote"):
            rentals.cancel_request(self.conn,{"rental":"RENT-FIR","canceled_at":seed.instant("10:50:00"),
                                              "reason":"Request not received at the counter"})
        self.assertEqual(rentals.rental_row(self.conn,"RENT-FIR")["state"],"open")
