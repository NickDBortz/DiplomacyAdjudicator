import re
from game.orders import Order, BuildOrder, DisbandOrder, HoldOrder, AdvanceOrder, SupportOrder, TransformOrder, ConvoyOrder, HomeOrder
from game.unit import Unit
from game.enums import NORTH_COAST, SOUTH_COAST, ARMY, FLEET, BUILD, DISBAND, HOME, SPRING_RETREAT_PHASE, FALL_RETREAT_PHASE, PLACEMENT_PHASE

class OrderParser:
    def __init__(self, adjudicator, game_state, order_generator):
        self.adjudicator = adjudicator
        self.game_state = game_state
        self.order_generator = order_generator
        self.allow_transformations = False

    def activate_transformations(self):
        self.allow_transformations = True

    def parse_order_string(self, order_string, owner=None):
        order_string = order_string.lower().strip()

        valid_orders = self.order_generator.generate_valid_orders(owner)
        found = False
        for order in valid_orders:
            if order_string == order.lower().strip():
                found = True
                break
            # If the order is an army movement that ends with a coastal specification, it's allowed to be attempted
            if re.match(r'^a \w\w\w - \w\w\w\((nc|sc)\)$', order_string):
                order_string = order_string[:-4]
                if order_string == order.lower().strip():
                    found = True
                    break
            # If the order includes "via convoy" for a non-adjacent territory, allow it
            # (since non-adjacent territories can only be reached via convoy anyway)
            if ' via convoy' in order_string and re.match(r'^a \w\w\w - \w\w\w( via convoy)?$', order_string):
                plain_order = order_string.replace(' via convoy', '')
                if plain_order == order.lower().strip():
                    # Check if destination is non-adjacent (only reachable via convoy)
                    try:
                        parts = plain_order.split(' - ')
                        if len(parts) == 2:
                            start_abbr = parts[0].split()[-1]
                            dest_abbr = parts[1].strip()
                            start_territory = self.game_state.get_territory(start_abbr)
                            dest_territory = self.game_state.get_territory(dest_abbr)
                            if start_territory and dest_territory:
                                # Only strip "via convoy" if destination is NOT adjacent
                                if dest_territory not in start_territory.adjacents:
                                    found = True
                                    order_string = plain_order
                                    break
                                # If destination IS adjacent, only accept if "via convoy" version was generated
                                elif order_string == order.lower().strip():
                                    found = True
                                    break
                    except:
                        pass
        if not found:
            return False

        order = self._parse_order_string(order_string, owner)
        if order is not None:
            if self.game_state.get_phase() == PLACEMENT_PHASE:
                # Placement is immediate and turn-based, so the order is never queued
                return self.adjudicator.place_unit(order, owner)
            # Preserve shorthand input while recording its uniquely reachable coast.
            if (isinstance(order, AdvanceOrder) and order.unit.type == FLEET and order.coast is None
                    and order.dest_territory.north_coast):
                reachable = [coast for coast in (NORTH_COAST, SOUTH_COAST)
                             if order.unit.can_traverse(order.dest_territory, coast)]
                if len(reachable) == 1:
                    order.coast = reachable[0]
            if self.adjudicator.queue_order(order, owner):
                order.unit.set_order(order)
                return True
        return False

    def _parse_order_string(self, order_string, owner=None):
        # Helper functions
        def expect_unit_type(split_order_string, idx):
            if idx < 0 or idx >= len(split_order_string):
                raise Exception()
            unit_type = split_order_string[idx]
            if unit_type not in ['a', 'f', BUILD.lower(), DISBAND.lower(), HOME.lower()]:
                raise Exception()
            return ARMY if unit_type == 'a' else FLEET if unit_type == 'f' else unit_type

        def expect_territory_abbr(split_order_string, idx, allow_coast=False):
            if idx < 0 or idx >= len(split_order_string):
                raise Exception()
            territory_abbr = split_order_string[idx]
            coast = None
            if allow_coast:
                split_terr_coast = territory_abbr.split('(')
                if len(split_terr_coast) > 1:
                    territory_abbr = split_terr_coast[0]
                    coast = split_terr_coast[1].split(')')[0]
                    if coast not in (NORTH_COAST.lower(), SOUTH_COAST.lower()):
                        raise Exception()
            terr = self.game_state.get_territory(territory_abbr)
            if terr is not None:
                return terr, coast
            raise Exception()

        def expect_order_type(split_order_string, idx):
            if idx < 0 or idx >= len(split_order_string):
                raise Exception()
            order_type = split_order_string[idx]
            if order_type not in ['h', '-', 's', 't', 't(nc)', 't(sc)', 'c', 'b']:
                raise Exception()
            return order_type

        try:
            # Split the string into parts
            split_order_string = order_string.strip().split(' ')
            idx = 0
            # Expect Unit type
            unit_type = expect_unit_type(split_order_string, idx)
            idx += 1

            if unit_type == BUILD.lower():
                unit_type = expect_unit_type(split_order_string, idx)
                idx += 1
                territory, coast = expect_territory_abbr(split_order_string, idx, allow_coast=True)
                idx += 1
                unit = Unit(owner if self.game_state.get_phase() == PLACEMENT_PHASE else territory.owner, unit_type, territory)
                return BuildOrder(unit, territory, coast)

            if unit_type == HOME.lower():
                territory, _ = expect_territory_abbr(split_order_string, idx)
                # The unit is only a placeholder that records who owns the order
                return HomeOrder(Unit(owner if owner is not None else territory.owner, ARMY, territory), territory)

            if unit_type == DISBAND.lower():
                unit_type = expect_unit_type(split_order_string, idx)
                idx += 1
                territory, _ = expect_territory_abbr(split_order_string, idx)
                idx += 1
                unit = territory.unit
                if unit is None or (unit.type != unit_type and not territory.is_coast):
                    raise Exception()
                return DisbandOrder(unit)

            # Expect Territory abbreviation
            territory, _ = expect_territory_abbr(split_order_string, idx)
            idx += 1
            # Expect Order type
            order_type = expect_order_type(split_order_string, idx)
            idx += 1

            # Get troop from territory
            phase = self.game_state.get_phase()
            if phase == SPRING_RETREAT_PHASE or phase == FALL_RETREAT_PHASE:
                unit = None
                for dislodged in self.adjudicator.gather_dislodged():
                    if dislodged.dislodged_from == territory:
                        unit = dislodged
                        break
            else:
                unit = territory.unit
            if unit is None or (unit.type != unit_type and not territory.is_coast):
                raise Exception()

            if order_type == 'h':
                return HoldOrder(unit)
            elif order_type == '-':
                dest_territory, coast = expect_territory_abbr(split_order_string, idx, allow_coast=True)
                idx += 1
                is_via_convoy = False
                if len(split_order_string) > idx+1:
                    is_via_convoy = split_order_string[idx].strip().lower() == 'via' and split_order_string[idx+1].strip().lower() == 'convoy'
                return AdvanceOrder(unit, dest_territory, coast, is_via_convoy)
            elif order_type == 's':
                supported_order_string = ' '.join(split_order_string[idx:])
                supported_order = self._parse_order_string(supported_order_string)
                if not isinstance(supported_order, Order):
                    raise Exception()
                return SupportOrder(unit, supported_order)
            elif order_type.startswith('t') and self.allow_transformations: # This is a house rule and isn't always allowed
                split_terr_coast = order_type.split('(')
                coast = None
                if len(split_terr_coast) > 1:
                    coast = split_terr_coast[1].split(')')[0]
                    if coast not in (NORTH_COAST.lower(), SOUTH_COAST.lower()):
                        raise Exception()
                return TransformOrder(unit, coast)
            elif order_type == 'c':
                if unit_type != FLEET:
                    raise Exception()
                advance_order_string = ' '.join(split_order_string[idx:])
                advance_order = self._parse_order_string(advance_order_string)
                if not isinstance(advance_order, AdvanceOrder):
                    raise Exception()
                return ConvoyOrder(unit, advance_order.unit, advance_order.dest_territory)
            else:
                raise Exception()
        except Exception:
            return None