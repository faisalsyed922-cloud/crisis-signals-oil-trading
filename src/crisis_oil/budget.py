"""Budget guard: stop before a match that could take the balance below the floor.

The token price has no default. It is read from the Console during the pilot and passed
in by the runner, so no made-up price can sit in the code.
"""

START_BALANCE = 16.25
FLOOR_BALANCE = 7.25


class BudgetGuard:
    def __init__(self, *, input_usd_per_million, output_usd_per_million,
                 start_balance=START_BALANCE, floor_balance=FLOOR_BALANCE):
        self._input_price = input_usd_per_million
        self._output_price = output_usd_per_million
        self.start_balance = start_balance
        self.floor_balance = floor_balance
        self.spent = 0.0

    @property
    def balance(self):
        return self.start_balance - self.spent

    def cost(self, *, input_tokens, output_tokens):
        return (
            input_tokens * self._input_price + output_tokens * self._output_price
        ) / 1_000_000

    def record(self, *, input_tokens, output_tokens):
        self.spent += self.cost(input_tokens=input_tokens, output_tokens=output_tokens)

    def record_lines(self, lines):
        """Add the spend of already-logged trace lines (used to resume a run)."""
        for line in lines:
            self.record(input_tokens=line["input_tokens"], output_tokens=line["output_tokens"])

    def can_start_match(self, *, worst_case_cost):
        # Round away float noise so a match landing exactly on the floor is allowed.
        return round(self.balance - worst_case_cost, 9) >= self.floor_balance
