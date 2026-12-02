"""Play every shipped variant through both application entry points."""
import asyncio
import json

import app as server
import pytest
from fastapi.testclient import TestClient
from game import web_api


VARIANTS = sorted(server.MAPS_DIR.glob('*/variants/*.json'))
CASES = [
    pytest.param(path, count, id=f'{path.parent.parent.name}-{path.stem}-{count}')
    for path in VARIANTS
    for count in (
        [int(key) for key in json.loads(path.read_text()).get('starting_units_by_player_count', {})]
        if json.loads(path.read_text()).get('escalation') else [None]
    )
]


class Socket:
    def __init__(self):
        self.messages = []

    async def send_json(self, message):
        self.messages.append(message)


class Session:
    def __init__(self, mode, path, count, monkeypatch):
        self.mode = mode
        self.map_id = path.parent.parent.name
        self.variant_id = path.stem
        self.variant = json.loads(path.read_text())
        self.client = TestClient(server.app)
        if mode == 'singleplayer':
            response = self.client.post('/games', json={
                'map': self.map_id, 'variant': self.variant_id, 'player_count': count or 2,
            })
            assert response.status_code == 200, response.text
            self.game_id = response.json()['game_id']
            self.game = server._games[self.game_id]
        else:
            powers = (
                [f'Player {i + 1}' for i in range(count)]
                if count else server._available_powers(self.map_id, self.variant_id)
            )
            members = [
                {'user_name': f'Player {i + 1}', 'selected_power': power}
                for i, power in enumerate(powers)
            ]
            members.append({'user_name': 'Observer', 'selected_power': 'Spectator'})
            self.lobby = {
                'id': 'variant-matrix', 'name': 'Variant matrix',
                'host': members[0]['user_name'], 'started': False,
                'variant': self.variant_id, 'settings': {'map': self.map_id},
                'players': members,
            }
            socket = Socket()
            monkeypatch.setattr(server, '_lobbies', {'Variant matrix': self.lobby})
            monkeypatch.setattr(server, '_lobby_sockets', {self.lobby['id']: {members[0]['user_name']: socket}})
            asyncio.run(server._handle_message(
                self.lobby['id'], members[0]['user_name'], json.dumps({'type': 'start_game'}),
            ))
            assert self.lobby['started'], socket.messages
            self.game = server._lobby_games[self.lobby['id']]

    def state(self):
        if self.mode == 'singleplayer':
            response = self.client.get(f'/games/{self.game_id}')
            assert response.status_code == 200
            return response.json()
        return server._game_views(self.lobby)[self.lobby['host']]

    def member_for(self, power):
        return next(
            member for member in self.lobby['players']
            if power in member['selected_power'].split(' / ')
        )

    def orders(self, power):
        if self.mode == 'singleplayer':
            response = self.client.get(f'/games/{self.game_id}/valid-orders', params={'power': power})
            assert response.status_code == 200, response.text
            return response.json()['valid_orders']
        member = self.member_for(power)
        return server._view(self.lobby, member['selected_power'], member['user_name'])['valid_orders']

    def submit(self, power, order):
        if self.mode == 'singleplayer':
            response = self.client.post(f'/games/{self.game_id}/orders', json={'power': power, 'order': order})
            assert response.status_code == 200, response.text
            return response.json()
        member = self.member_for(power)
        return server._handle_game_message(self.lobby, member['user_name'], 'submit_order', {
            'power': member['selected_power'], 'order': order,
        })[0]

    def resolve(self):
        if self.mode == 'singleplayer':
            response = self.client.post(f'/games/{self.game_id}/resolve')
            assert response.status_code == 200, response.text
        else:
            for kind in ('reveal_orders', 'resolve'):
                reply, _ = server._handle_game_message(self.lobby, self.lobby['host'], kind, {})
                assert reply['ok'], reply
        return self.state()

    def round_trip(self):
        before = web_api.get_state(self.game)
        if self.mode == 'singleplayer':
            saved = web_api.serialize_game(self.game, self.map_id)
            restored = web_api.restore_game(
                json.loads(json.dumps(saved)),
                str(server.MAPS_DIR / self.map_id / f'{self.map_id}.json'),
                variant=self.variant, power_groups=self.game.game_state.power_groups,
            )
            server._games[self.game_id] = restored
        else:
            saved = server._game_save_data(self.lobby)
            server._restore_lobby_game(self.lobby, json.loads(json.dumps(saved)))
            restored = server._lobby_pending_games.pop(self.lobby['id'])
            server._lobby_games[self.lobby['id']] = restored
        self.game = restored
        assert web_api.get_state(restored) == before

    def vote_draw(self):
        if self.mode == 'singleplayer':
            for power in web_api.playable_powers(self.game):
                response = self.client.post(f'/games/{self.game_id}/draw', json={'power': power})
                assert response.status_code == 200, response.text
        else:
            for member in self.lobby['players']:
                if member['selected_power'] == 'Spectator':
                    continue
                reply, _ = server._handle_game_message(self.lobby, member['user_name'], 'draw', {
                    'power': member['selected_power'],
                })
                assert reply['ok'], reply
        assert self.state()['draw']


@pytest.fixture(autouse=True)
def isolate_games(monkeypatch):
    for name in ('_games', '_lobby_games', '_lobby_pending_games'):
        monkeypatch.setattr(server, name, {})


@pytest.fixture(params=['singleplayer', 'multiplayer'])
def mode(request):
    return request.param


def build_starting_units(session, count):
    game = session.game
    state = game.game_state
    if count:
        quota = session.variant['starting_units_by_player_count'][str(count)]
        assert state.get_phase() == 'Placement'
        assert state.starting_units == quota
        assert len(state.player_list) == count
        assert all(t.owner is None and t.home_owner is None for t in state.territory_list)
        assert session.state()['placements_remaining'] == quota * count
        if session.mode == 'singleplayer':
            response = session.client.post(f'/games/{session.game_id}/resolve')
            assert response.status_code == 400
            assert state.get_phase() == 'Placement'
        session.round_trip()
        state = session.game.game_state
        for index in range(quota * count):
            placer = state.current_placer()
            other = next(player for player in state.player_list if player is not placer)
            assert not session.submit(other.name, 'Build A PAR')['ok']
            options = session.orders(placer.name)
            # Use supply centers first so every player survives the opening year.
            order = next((order for order in options if order.startswith('Build A ')
                          and state.get_territory(order.split()[2]).is_supply_center),
                         next(order for order in options if order.startswith('Build A ')))
            assert session.submit(placer.name, order)['ok']
            assert len(placer.units) == index // count + 1
        assert all(len(player.units) == quota for player in state.player_list)
    else:
        assert state.get_phase() == 'Adjustment'
        expected = json.loads((server.MAPS_DIR / session.map_id / f'{session.map_id}.json').read_text())
        assert {p.name for p in state.player_list} == {
            p['name'] for p in expected['players'] + session.variant.get('add_power', [])
        }
        owners = {t['name']: t['owner'] or None for t in expected['territories']}
        for change in session.variant.get('modify_ownership', []):
            owners[change['territory_name']] = change['new_owner'] or None
        assert {t.name: t.owner.name if t.owner else None for t in state.territory_list} == owners
        assert all(t.home_owner is t.owner for t in state.territory_list)
        assert state.power_groups == session.variant.get('power_groups')
        for player in state.player_list:
            if player.name in session.variant.get('make_neutral', []) + session.variant.get('coin_flip', []):
                continue
            while True:
                options = session.orders(player.name)
                order = next((o for o in options if o.startswith('Build A ')), None)
                if order is None:
                    break
                assert session.submit(player.name, order)['ok']
        session.resolve()
        assert all(
            len(player.units) == len(player.get_supply_centers(state.territory_list))
            for player in state.player_list if player.name not in session.variant.get('coin_flip', [])
        )
        assert all(not state.get_player(name).units for name in session.variant.get('coin_flip', []))
    assert state.get_phase() == 'Spring'


@pytest.mark.parametrize(('path', 'count'), CASES)
def test_every_variant_opening_year_and_restore(mode, path, count, monkeypatch):
    session = Session(mode, path, count, monkeypatch)
    assert session.game.game_state.year == session.variant.get('start_date', 1901)
    for power in session.variant.get('make_neutral', []) + session.variant.get('coin_flip', []):
        assert power not in session.state()['playable_powers']
        if mode == 'singleplayer':
            response = session.client.get(f'/games/{session.game_id}/valid-orders', params={'power': power})
            assert response.status_code == 400
            assert not session.submit(power, 'Build A ROM')['ok']
    build_starting_units(session, count)
    state = session.game.game_state
    start_year = state.year
    neutral = session.variant.get('make_neutral', [])
    neutral_positions = {
        unit.territory.abbr for player in state.player_list if player.name in neutral for unit in player.units
    }
    if session.mode == 'multiplayer':
        assert server._game_views(session.lobby)['Observer']['valid_orders'] == []
        reply, _ = server._handle_game_message(session.lobby, 'Observer', 'resolve', {})
        assert not reply['ok']

    for phase in ('Spring', 'Fall'):
        assert state.get_phase() == phase
        moved = None
        for player in state.player_list:
            if player.name in neutral + session.variant.get('coin_flip', []):
                continue
            for unit in player.units:
                order = f'A {unit.territory.abbr} H'
                if phase == 'Spring' and moved is None:
                    move = next((option for option in session.orders(player.name)
                                 if option.startswith(f'A {unit.territory.abbr} - ')
                                 and state.get_territory(option.split()[3]).unit is None
                                 and not state.get_territory(option.split()[3]).is_supply_center), None)
                    if move:
                        order = move
                        moved = (unit, order.split()[3])
                assert session.submit(player.name, order)['ok']
        if session.mode == 'multiplayer':
            views = server._game_views(session.lobby)
            assert not views['Observer']['orders']
            for member in session.lobby['players'][:-1]:
                assert all(order['owner'] in member['selected_power'].split(' / ')
                           for order in views[member['user_name']]['orders'])
        session.resolve()
        if phase == 'Spring':
            assert moved is not None
            assert moved[0].territory.abbr == moved[1]
            session.round_trip()
            state = session.game.game_state
    assert state.year == start_year + 1
    assert {unit.territory.abbr for player in state.player_list if player.name in neutral
            for unit in player.units} == neutral_positions
    for power in session.variant.get('coin_flip', []):
        assert sum(power in group for group in state.power_groups) == 1
        assert 'Build A ROM' in session.orders(power)
        assert session.submit(power, 'Build A ROM')['ok']
    if state.get_phase() == 'Home Selection':
        for player in state.player_list:
            options = [order for order in session.orders(player.name) if order.startswith('Home ')]
            for order in options[:3]:
                assert session.submit(player.name, order)['ok']
        session.resolve()
    if count:
        for player in state.player_list:
            homes = [t for t in state.territory_list if t.home_owner is player]
            assert len(homes) == min(3, len(player.get_supply_centers(state.territory_list)))
            assert all(t.owner is player and t.is_supply_center for t in homes)
    # Resolve any pending builds, then verify a playable second year survives a save round trip.
    if state.get_phase() == 'Adjustment':
        session.resolve()
    assert state.get_phase() == 'Spring'
    session.round_trip()
    session.vote_draw()


@pytest.mark.parametrize(('path', 'count'), CASES)
def test_every_variant_victory_threshold(mode, path, count, monkeypatch):
    session = Session(mode, path, count, monkeypatch)
    state = session.game.game_state
    threshold = session.variant.get('win_count', 18)
    group = state.power_groups[0] if state.power_groups else [state.player_list[0].name]
    centers = [t for t in state.territory_list if t.is_supply_center]
    for center in centers:
        center.owner = None
    for index, center in enumerate(centers[:threshold - 1]):
        center.owner = state.get_player(group[index % len(group)])
    state.set_phase('Fall')
    session.resolve()
    assert state.winner is None
    centers[threshold - 1].owner = state.get_player(group[0])
    state.set_phase('Fall')
    session.resolve()
    assert state.get_winner_name() == ' / '.join(group)


@pytest.mark.parametrize('payload', [
    {'map': '../missing'},
    {'variant': '../missing'},
    {'variant': 'escalation_variant', 'player_count': 1},
    {'variant': 'escalation_variant', 'player_count': 7},
])
def test_singleplayer_rejects_unavailable_variants_and_counts(payload):
    response = TestClient(server.app).post('/games', json=payload)
    assert response.status_code == 400
    assert not server._games


def test_singleplayer_default_and_variant_discovery():
    client = TestClient(server.app)
    response = client.post('/games')
    assert response.status_code == 200
    assert response.json()['state']['phase'] == 'Adjustment'
    assert response.json()['state']['year'] == 1901
    assert len(response.json()['state']['playable_powers']) == 7
    for map_id in {path.parent.parent.name for path in VARIANTS}:
        response = client.get(f'/maps/{map_id}/variants')
        assert response.status_code == 200
        listed = {variant['id']: variant for variant in response.json()}
        assert set(listed) == {path.stem for path in VARIANTS if path.parent.parent.name == map_id}
        for path in VARIANTS:
            if path.parent.parent.name == map_id:
                config = json.loads(path.read_text())
                assert listed[path.stem]['player_counts'] == [
                    int(count) for count in config.get('starting_units_by_player_count', {})
                ]


@pytest.mark.parametrize('count', [True, 2.5, '2', None])
def test_singleplayer_requires_an_integer_player_count(count):
    response = TestClient(server.app).post('/games', json={
        'variant': 'escalation_variant', 'player_count': count,
    })
    assert response.status_code == 422
    assert not server._games
