import json
from pathlib import Path

import app as server
import pytest
from game import web_api
from game.enums import ARMY, FLEET

DATA = Path(__file__).resolve().parents[1] / 'data' / 'maps' / 'classic_map'
MAP = str(DATA / 'classic_map.json')
VARIANT = json.loads((DATA / 'variants' / 'escalation_variant.json').read_text())
NAMES = ['Alice', 'Bob', 'Carol']


def new_game(names=NAMES):
    return web_api.new_game(MAP, variant=VARIANT, escalation_players=list(names))


def place(game, name, order):
    return game.submit_order(order, game.game_state.get_player(name))


def place_all(game, territories):
    """Players alternate placing armies on the given territories, in turn order."""
    for abbr in territories:
        placer = game.game_state.current_placer()
        assert place(game, placer.name, f'Build A {abbr}'), abbr


def land_territories(game, count):
    return [t.abbr for t in game.game_state.territory_list if t.is_supply_center and t.abbr != 'STP'][:count]


def test_starting_units_follow_player_count():
    assert new_game(NAMES).game_state.starting_units == 8
    assert new_game(NAMES[:2]).game_state.starting_units == 12
    with pytest.raises(ValueError):
        new_game(['A'])


def test_escalation_has_no_preexisting_powers_or_ownership():
    game = new_game()
    state = game.game_state
    assert [p.name for p in state.player_list] == NAMES
    assert state.get_phase() == 'Placement'
    assert all(t.owner is None and t.home_owner is None for t in state.territory_list)


def test_placement_is_turn_based_and_then_spring_starts():
    game = new_game()
    state = game.game_state
    first = state.current_placer()
    other = next(p for p in state.player_list if p is not first)

    assert game.order_generator.generate_valid_orders(other) == []
    assert not place(game, other.name, 'Build A PAR')
    assert place(game, first.name, 'Build A PAR')
    assert state.get_territory('PAR').unit.owner is first
    # An occupied territory is no longer available, and the turn has moved on
    assert not place(game, first.name, 'Build A MAR')
    assert state.current_placer() is not first

    remaining = [t.abbr for t in state.territory_list if t.abbr != 'PAR' and t.unit is None and t.is_supply_center]
    place_all(game, remaining[:len(NAMES) * 8 - 1])
    assert state.get_phase() == 'Spring'
    assert state.year == 1901
    assert all(len(p.units) == 8 for p in state.player_list)


def test_placement_accepts_fleets_only_on_water_or_coasts():
    game = new_game()
    placer = game.game_state.current_placer()
    orders = game.order_generator.generate_valid_orders(placer)
    assert 'Build A PAR' in orders
    assert 'Build F PAR' not in orders
    assert 'Build A NTH' not in orders
    assert 'Build F NTH' in orders
    assert 'Build F STP(nc)' in orders
    assert place(game, placer.name, 'Build F NTH')
    assert game.game_state.get_territory('NTH').unit.type == FLEET


def test_valid_orders_only_for_current_placer():
    game = new_game()
    state = game.game_state
    placer = state.current_placer()
    other = next(p for p in state.player_list if p is not placer)
    assert web_api.get_valid_orders(game, placer)
    assert web_api.get_valid_orders(game, other) == []
    assert web_api.get_state(game)['placing_player'] == placer.name


def play_to_home_selection(game):
    state = game.game_state
    centers = [t for t in state.territory_list if t.is_supply_center]
    # Give Alice five supply centers (so she must choose homes) and Bob two
    for center in centers[:5]:
        center.owner = state.get_player('Alice')
    for center in centers[5:7]:
        center.owner = state.get_player('Bob')
    state.set_phase('Fall')
    game.adjudicator.resolve_orders()
    return centers


def test_home_selection_after_fall():
    game = new_game()
    state = game.game_state
    centers = play_to_home_selection(game)
    alice, bob = state.get_player('Alice'), state.get_player('Bob')

    assert state.get_phase() == 'Home Selection'
    assert state.year == 1902
    options = game.order_generator.generate_valid_orders(alice)
    assert sorted(options) == sorted(f'Home {c.abbr}' for c in centers[:5])
    # Bob controls three or fewer, so he has nothing to choose
    assert game.order_generator.generate_valid_orders(bob) == []

    assert place_home(game, alice, centers[4])
    assert not place_home(game, alice, centers[4])  # duplicate
    assert not game.submit_order(f'Home {centers[6].abbr}', alice)  # not controlled by Alice
    assert place_home(game, alice, centers[2])
    assert place_home(game, alice, centers[0])
    assert not place_home(game, alice, centers[1])  # only three
    assert web_api.get_valid_orders(game, alice) == []

    game.adjudicator.resolve_orders()
    homes = {t.abbr for t in state.territory_list if t.home_owner is alice}
    assert homes == {centers[4].abbr, centers[2].abbr, centers[0].abbr}
    assert {t.abbr for t in state.territory_list if t.home_owner is bob} == {c.abbr for c in centers[5:7]}
    assert state.get_phase() == 'Adjustment'

    orders = game.order_generator.generate_valid_orders(alice)
    assert all(order.split()[-1] in homes or order.split()[-1].split('(')[0] in homes for order in orders)


def place_home(game, player, territory):
    return game.submit_order(f'Home {territory.abbr}', player)


def test_unsubmitted_home_selection_is_filled_in():
    game = new_game()
    state = game.game_state
    play_to_home_selection(game)
    game.adjudicator.resolve_orders()
    alice = state.get_player('Alice')
    assert len([t for t in state.territory_list if t.home_owner is alice]) == 3


def test_home_selection_is_skipped_when_nobody_has_a_choice():
    game = new_game()
    state = game.game_state
    paris = state.get_territory('PAR')
    paris.owner = state.get_player('Alice')
    state.set_phase('Fall')
    game.adjudicator.resolve_orders()
    assert paris.home_owner is state.get_player('Alice')
    # Alice has an owned supply center and no units, so she builds next
    assert state.get_phase() == 'Adjustment'
    assert 'Build A PAR' in game.order_generator.generate_valid_orders(state.get_player('Alice'))


def test_save_round_trip_keeps_homes_and_players():
    game = new_game()
    state = game.game_state
    place_all(game, land_territories(game, 3))
    saved = web_api.serialize_game(game, 'classic_map')
    restored = web_api.restore_game(json.loads(json.dumps(saved)), MAP, variant=VARIANT)
    assert [p.name for p in restored.game_state.player_list] == NAMES
    assert restored.game_state.get_phase() == 'Placement'
    assert restored.game_state.current_placer().name == game.game_state.current_placer().name


def make_lobby(players):
    return {
        'id': 'escalation-lobby',
        'host': players[0],
        'started': True,
        'players': [{'user_name': name, 'selected_power': name} for name in players],
        'settings': {'map': 'classic_map'},
        'variant': 'escalation_variant',
    }


def test_server_only_lets_the_current_player_place(monkeypatch):
    game = new_game()
    lobby = make_lobby(NAMES)
    monkeypatch.setitem(server._lobby_games, lobby['id'], game)
    placer = game.game_state.current_placer().name
    other = next(name for name in NAMES if name != placer)

    wrong, _ = server._handle_game_message(lobby, other, 'submit_order', {'power': other, 'order': 'Build A PAR'})
    assert not wrong['ok'] and 'turn' in wrong['error']
    right, views = server._handle_game_message(lobby, placer, 'submit_order', {'power': placer, 'order': 'Build A PAR'})
    assert right['ok']
    assert set(views) == set(NAMES)
    assert views[other]['placing_player'] != placer
    assert views[other]['power_colors'] == {p.name: p.color for p in game.game_state.player_list}

    resolve, _ = server._handle_game_message(lobby, lobby['host'], 'resolve', {})
    assert not resolve['ok']


def test_lobby_assigns_escalation_powers_by_user_name():
    lobby = {
        'id': 'x', 'variant': 'escalation_variant', 'settings': {'map': 'classic_map'},
        'players': [{'user_name': 'Alice', 'selected_power': None},
                    {'user_name': 'Bob', 'selected_power': 'Spectator'}],
    }
    server._default_escalation_powers(lobby)
    assert [p['selected_power'] for p in lobby['players']] == ['Alice', 'Spectator']
    assert server._escalation_players(lobby) == ['Alice']
    assert server._power_choice_is_valid(lobby, 'Alice', 'Alice')
    assert not server._power_choice_is_valid(lobby, 'Alice', 'England')
