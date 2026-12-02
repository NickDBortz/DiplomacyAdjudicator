const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const root = path.join(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'docs', 'singleplayer.js'), 'utf8');
const variantDirectory = path.join(root, 'server', 'data', 'maps', 'classic_map', 'variants');
const variants = fs.readdirSync(variantDirectory).filter(file => file.endsWith('.json')).map(file => {
    const config = JSON.parse(fs.readFileSync(path.join(variantDirectory, file), 'utf8'));
    return {
        id: file.replace('.json', ''), name: file,
        player_counts: Object.keys(config.starting_units_by_player_count || {}).map(Number),
        config,
    };
});

function createScreen() {
    function element() {
        return {
            value: '', children: [], listeners: {}, textContent: '', hidden: false,
            classList: { add() {} },
            addEventListener(type, handler) { this.listeners[type] = handler; },
            appendChild(child) { this.children.push(child); },
            replaceChildren(...children) {
                this.children = children;
                this.value = children[0]?.value || '';
            },
            set innerHTML(value) { this.children = []; this.value = ''; },
        };
    }
    const elements = Object.fromEntries([
        'info', 'variant-select', 'player-count', 'escalation-player-count', 'greatpower',
        'resolve', 'new-game', 'outome-new-game', 'draw', 'back-to-menu',
    ].map(id => [id, element()]));
    const calls = [];
    let responseState;
    const window = { diplomacy: { state: null } };
    const context = vm.createContext({
        window, console, Option: function(text, value) { this.textContent = text; this.value = value; },
        document: { getElementById: id => elements[id], createElement: element },
        bindOrderSubmission() {}, setOrderPicker() {}, resetOrderFilters() {}, setOrderMessage() {},
        render(state) { window.diplomacy.state = state; },
        async request(method, url, payload) {
            calls.push({ method, url, payload });
            if (url === '/maps/classic_map/variants') return variants;
            if (url === '/games') return { game_id: 'test-game', state: responseState };
            if (url.endsWith('/resolve')) return responseState;
            if (url.includes('/valid-orders?')) return { valid_orders: [] };
            throw new Error(`Unexpected request: ${method} ${url}`);
        },
    });
    vm.runInContext(source.slice(0, source.indexOf('init().catch(')), context);
    return { context, elements, calls, setState(state) { responseState = state; } };
}

test('singleplayer offers all variants and the supported escalation player counts', async () => {
    const { context, elements } = createScreen();
    await context.loadVariants();
    assert.deepEqual(elements['variant-select'].children.map(option => option.value), variants.map(v => v.id));
    assert.equal(elements['variant-select'].value, 'standard_variant');
    assert.equal(elements['escalation-player-count'].hidden, true);

    elements['variant-select'].value = 'escalation_variant';
    elements['variant-select'].listeners.change();
    assert.equal(elements['escalation-player-count'].hidden, false);
    assert.deepEqual(elements['player-count'].children.map(option => option.value), ['2', '3', '4', '5', '6']);
});

for (const variant of variants) {
    for (const count of variant.player_counts.length ? variant.player_counts : [2]) {
        test(`singleplayer starts ${variant.id} with ${count} players and shows only playable powers`, async () => {
            const { context, elements, calls, setState } = createScreen();
            await context.loadVariants();
            elements['variant-select'].value = variant.id;
            elements['variant-select'].listeners.change();
            elements['player-count'].value = String(count);
            const map = JSON.parse(fs.readFileSync(path.join(root, 'server', 'data', 'maps', 'classic_map', 'classic_map.json'), 'utf8'));
            const players = variant.config.escalation
                ? Array.from({ length: count }, (_, index) => ({ name: `Player ${index + 1}` }))
                : [...map.players, ...variant.config.add_power || []];
            const excluded = [...variant.config.make_neutral || [], ...variant.config.coin_flip || []];
            const playable = players.map(player => player.name).filter(name => !excluded.includes(name));
            setState({ players, playable_powers: playable, units: [] });
            await context.window.diplomacy.newGame();
            const post = calls.find(call => call.url === '/games');
            assert.equal(post.payload.variant, variant.id);
            assert.equal(post.payload.player_count, count);
            assert.deepEqual(elements.greatpower.children.map(option => option.value), ['', ...playable]);
        });
    }
}

test('resolving the first year makes an assigned coin-flip power selectable', async () => {
    const { context, elements, setState } = createScreen();
    await context.loadVariants();
    setState({
        phase: 'Spring', players: [{ name: 'France' }, { name: 'Italy' }],
        playable_powers: ['France'], units: [],
    });
    await context.window.diplomacy.newGame();
    elements.greatpower.value = 'France';
    elements.greatpower.listeners.change();
    setState({
        phase: 'Adjustment', players: [{ name: 'France' }, { name: 'Italy' }],
        playable_powers: ['France', 'Italy'], units: [],
    });
    await context.window.diplomacy.resolve();
    assert.deepEqual(elements.greatpower.children.map(option => option.value), ['', 'France', 'Italy']);
    assert.equal(elements.greatpower.value, 'France');
});
