from game.enums import ADJUSTMENT_PHASE, SPRING_PHASE, SPRING_RETREAT_PHASE, FALL_PHASE, FALL_RETREAT_PHASE, HOME_PHASE, PLACEMENT_PHASE

class GameState:
    def __init__(self, players, territories, power_groups=None, neutral_powers=None, start_date=1901, escalation=False, starting_units=0):
        self.players = {}
        for player in players:
            self.players[player.name.lower()] = player 
        self.player_list = players
        self.territories = {}
        for territory in territories:
            self.territories[territory.name.lower()] = territory
            self.territories[territory.abbr.lower()] = territory
        self.territory_list = territories

        self.power_groups = power_groups
        self.neutral_powers = neutral_powers

        self.escalation = escalation
        self.starting_units = starting_units

        self.resolution_phases = [ADJUSTMENT_PHASE, SPRING_PHASE, SPRING_RETREAT_PHASE, FALL_PHASE, FALL_RETREAT_PHASE]
        if escalation:
            # Players choose home supply centers before building
            self.resolution_phases.insert(0, HOME_PHASE)
        self.cycle_length = len(self.resolution_phases)
        if escalation:
            # Placement happens once, before the first Spring, so it sits outside the yearly cycle
            self.resolution_phases.append(PLACEMENT_PHASE)
        self.resolution_phase = 0
        
        self.start_year = start_date
        self.year = start_date
        self.winner = None
        self.winner_name = None
        self.draw = False
        self.draw_votes = []

        self.queued_orders = []

    def vote_draw(self, player, voters=None):
        """Records a draw vote. `voters` limits who must agree (e.g. only powers someone controls);
        by default every power that still has supply centers must vote."""
        if player not in self.draw_votes:
            self.draw_votes.append(player)
        self.check_draw(voters)

    def check_draw(self, voters=None):
        """Ends the game in a draw once every eligible power still holding supply centers has voted."""
        if not self.draw_votes:
            return False
        eligible = self.player_list if voters is None else voters
        for p in eligible:
            if p.get_supply_centers(self.territory_list) and p not in self.draw_votes:
                return False
        self.draw = True
        return True

    def get_player(self, name):
        if len(name.split('/')) > 1:
            names = [n.lower().strip() for n in name.split('/') if n.strip()]
            players = []
            for n in names:
                if n in self.players:
                    players.append(self.players[n])
            return players
        else:
            name = name.lower().strip()
            if name in self.players:
                return self.players[name]
            return None

    def get_territory(self, name):
        name = name.lower().strip()
        if name in self.territories:
            return self.territories[name]
        return None

    def queue_order(self, order):
        self.queued_orders.append(order)

    def get_orders(self):
        return self.queued_orders

    def remove_queued_order(self, order):
        if order in self.queued_orders:
            self.queued_orders.remove(order)

    def clear_queued_orders(self):
        self.queued_orders.clear()

    def get_phase(self):
        return self.resolution_phases[self.resolution_phase]

    def set_phase(self, phase):
        if phase not in self.resolution_phases:
            return
        self.resolution_phase = self.resolution_phases.index(phase)

    def get_winner(self):
        return self.winner

    def get_winner_name(self):
        return self.winner_name or (self.winner.name if self.winner else None)

    def set_winner(self, winner, name=None):
        self.winner = winner
        self.winner_name = name or (winner.name if winner else None)

    def current_placer(self):
        """Escalation: the player whose turn it is to place a unit, or None when placement is over."""
        if not self.escalation or self.get_phase() != PLACEMENT_PHASE or not self.player_list:
            return None
        placed = sum(len(player.units) for player in self.player_list)
        if placed >= self.starting_units * len(self.player_list):
            return None
        return self.player_list[placed % len(self.player_list)]

    def advance_phase(self, skip_retreat=False, skip_adjustment=False):
        if self.get_phase() == PLACEMENT_PHASE:
            self.set_phase(SPRING_PHASE)
            return

        self.resolution_phase += 1
        if self.resolution_phase >= self.cycle_length:
            self.resolution_phase = 0
            self.year += 1

        if skip_retreat or skip_adjustment:
            self.advance_phase()

    def build_unit(self, unit, territory, coast):
        territory.set_unit(unit, coast)
        territory.owner.add_unit(unit)

    def disband_unit(self, unit):
        if unit.territory is not None:
            unit.territory.set_unit(None)
            unit.territory = None
        unit.owner.remove_unit(unit)
        unit.disbanded = True

    def retreat_unit(self, unit):
        unit.dislodged = False
        unit.dislodge_from = None
        destination = unit.order.dest_territory
        destination_owner = destination.owner
        unit.set_territory(destination)
        destination.set_unit(unit, coast=unit.order.coast)
        destination.owner = destination_owner
        unit.reset_order()