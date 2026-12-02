from game.map_loader import MapLoader
from game.state import GameState
from game.adjudicator import Adjudicator
from game.order_parser import OrderParser
from game.renderer import BlankRenderer, CV2Renderer
from game.order_generator import OrderGenerator
from game.enums import ADJUSTMENT_PHASE, SPRING_RETREAT_PHASE, FALL_RETREAT_PHASE, PLACEMENT_PHASE

def starting_units_for(variant, player_count):
    """Units each player places in an escalation game, by the number of players in the lobby."""
    by_count = variant.get('starting_units_by_player_count') or variant.get('starting_unit_by_player_count') or {}
    units = by_count.get(str(player_count))
    if not isinstance(units, int) or isinstance(units, bool) or units < 1:
        raise ValueError(f'The escalation variant does not support {player_count} players.')
    return units

class Game:
    def __init__(self, json_file='data/maps/classic_map/classic_map.json', start_phase=None, neutral_powers=None, render=True, allow_transformations=False, power_groups=None, variant=None, escalation_players=None):
        self.variant = variant or {}
        if neutral_powers is None:
            neutral_powers = self.variant.get('make_neutral')
        if power_groups is None:
            groups = self.variant.get('power_groups')
            power_groups = [list(group) for group in groups] if groups is not None else None
        # Create a map loader to load the json file and populate the rest of the objects
        loader = MapLoader(json_file, variant=variant, escalation_players=escalation_players)

        players, territories, supply_centers_to_win, width, height, vertices, water_color, territories_obj, start_date = loader.load_map_json()

        if power_groups is None and self.variant.get('coin_flip'):
            power_groups = [[player.name] for player in players
                            if player.name not in self.variant['coin_flip']
                            and player.name not in (neutral_powers or [])]
        escalation = bool(variant and variant.get('escalation'))
        starting_units = starting_units_for(variant, len(players)) if escalation else 0

        self.game_state = GameState(
            players, territories, power_groups=power_groups, neutral_powers=neutral_powers, start_date=start_date,
            escalation=escalation, starting_units=starting_units
        )
        self.adjudicator = Adjudicator(self.game_state, supply_centers_to_win)
        self.order_generator = OrderGenerator(self.game_state, self.adjudicator)
        self.order_parser = OrderParser(self.adjudicator, self.game_state, self.order_generator)
        if render:
            self.renderer = CV2Renderer(width, height, vertices, water_color, territories_obj, self.game_state)
        else:
            self.renderer = BlankRenderer()

        if start_phase is None:
            start_phase = PLACEMENT_PHASE if escalation else ADJUSTMENT_PHASE
        self.game_state.set_phase(start_phase)
        if allow_transformations:
            self.order_parser.activate_transformations()

        # If there are any neutral powers, build units on home supply centers at the start. These will do nothing else the rest of the game
        if neutral_powers is not None:
            self._init_neutral_powers(neutral_powers)

    def _init_neutral_powers(self, neutral_powers):
        for power_name in neutral_powers:
            power = self.game_state.get_player(power_name)
            for territory in self.game_state.territory_list:
                if territory.home_owner == power and territory.is_supply_center:
                    self.submit_order(f'Build A {territory.abbr}', power)

    def submit_order(self, order, owner=None):
        return self.order_parser.parse_order_string(order, owner)

    def do_gameplay_loop(self):
        while True:
            self.renderer.render()

            phase = self.game_state.get_phase()
            print(f'{phase} Phase, {self.game_state.year}')

            # Request any number of orders until told to stop
            self._get_user_orders()

            # If a draw proposal has succeeded, render the final frame and break
            if self.game_state.draw:
                print('All remaining players have chosen to draw.')
                self.renderer.render(wait=True)
                break

            # Render the orders
            self.renderer.render()

            # Wait for Enter before resolving the orders
            input('Press Enter to resolve...')

            # Resolve the orders
            self.adjudicator.resolve_orders()

            # If there is a winner, render the final frame and break
            if self.game_state.winner is not None:
                print(f'{self.game_state.get_winner_name()} wins!')
                self.renderer.render(wait=True)
                break

    def _get_user_orders(self):
        phase = self.game_state.get_phase()

        # If the phase is a retreat phase, list the players that need to retreat troops
        if phase in [SPRING_RETREAT_PHASE, FALL_RETREAT_PHASE]:
            players = []
            dislodged = self.adjudicator.gather_dislodged()
            for d in dislodged:
                if d.owner not in players:
                    players.append(d.owner)
            for player in players:
                print(f'{player.name} has dislodged units that need to retreat.')

        # If the phase is an adjustment phase, list the players that need to build/disband troops
        if phase == ADJUSTMENT_PHASE:
            for player in self.game_state.player_list:
                units_to_build = player.units_to_build(self.game_state.territory_list)
                if units_to_build > 0:
                    print(f'{player.name} has {units_to_build} units to build.')
                elif units_to_build < 0:
                    print(f'{player.name} has {-units_to_build} units to disband.')

        # List of players who can choose to draw (must be an active player)
        no_draw_list = [player.name for player in self.game_state.player_list if len(player.get_supply_centers(self.game_state.territory_list)) > 0]
        draw_proposed = False

        # Until told to stop, ask for orders
        while True:
            if draw_proposed:
                print('A draw has been proposed. Order "draw" to vote to draw.')
            user_name = input('Name of Great Power (e.g. Russia; q to stop): ').lower().strip()

            # If q, stop
            if user_name == 'q':
                break

            # Match user name to power
            player = self.game_state.get_player(user_name)
            if player is None:
                print('Invalid Great Power; please try again')
                continue

            while True:
                # If the phase is a retreat phase, list the units this player has that still need to retreat
                if phase in [SPRING_RETREAT_PHASE, FALL_RETREAT_PHASE]:
                    dislodged = self.adjudicator.gather_dislodged()
                    for d in dislodged:
                        if d.owner == player and d.order is None:
                            unit_type = d.type
                            territory = d.dislodged_from
                            print(f'{unit_type} in {territory} has been dislodged and needs to retreat.')

                # If the phase is an adjustment phase, list the units this player still needs to build/disband
                if phase == ADJUSTMENT_PHASE:
                    units_to_build = player.units_to_build(self.game_state.territory_list)
                    if units_to_build > 0:
                        print(f'{player.name} has {units_to_build} units to build.')
                    elif units_to_build < 0:
                        print(f'{player.name} has {-units_to_build} units to disband.')
                    else:
                        print(f'{player.name} has no units to build/disband.')

                # Get the order
                order = input('Enter your order (q to stop, draw to propose a draw): ').strip()
                if order.lower() == 'q':
                    break

                # If the order is to propose a draw, add to draw list
                if order.lower() == 'draw':
                    if player.name in no_draw_list:
                        no_draw_list.remove(player.name)
                        draw_proposed = True
                        if not no_draw_list:
                            self.game_state.draw = True
                            return
                        break

                valid = self.order_parser.parse_order_string(order, player)
                if not valid:
                    print('Invalid Order; please try again')

        if len(no_draw_list) == 0 and draw_proposed:
            self.game_state.draw = True