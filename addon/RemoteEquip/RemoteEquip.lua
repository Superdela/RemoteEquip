_addon.name = 'RemoteEquip'
_addon.version = '1.6.0'
_addon.commands = {'remoteequip'}
_addon.author = 'Psyn'

require('luau')
local packets = require('packets')
local socket = require('socket')
local icon_extractor = require('icon_extractor')
local res = require('resources')
local ok_ext, extdata = pcall(require, 'extdata')

-- augments on one item (from its extdata), as text lines; nil if none
local function augments_of(it)
    if not ok_ext or type(it) ~= 'table' or type(it.extdata) ~= 'string' or #it.extdata ~= 24 then return nil end
    local ok, dec = pcall(extdata.decode, it)
    if not ok or type(dec) ~= 'table' or type(dec.augments) ~= 'table' then return nil end
    local rank = (type(dec.rank) == 'number' and dec.rank > 0) and dec.rank or nil
    local out = {}
    for _, a in ipairs(dec.augments) do
        if type(a) == 'string' and a ~= '' and a:lower() ~= 'none' then
            if rank and a:match('^Path:') then a = a .. ' Rank ' .. tostring(rank) end
            out[#out + 1] = (a:gsub('[|\t\n\1\2]', ' '))
        end
    end
    return #out > 0 and out or nil
end
local function aug_text(augs) return augs and table.concat(augs, '\1') or '' end

-- UDP Outbound Socket (sends state to Python viewer on port 19890)
-- The viewer also replies straight to this socket (REFRESH, LIST, EQUIP), so every
-- window can hear it (only one window can own the shared port 19891 below).
local udp = socket.udp()
udp:setpeername('127.0.0.1', 19890)
udp:settimeout(0)

-- UDP Inbound Socket (listens for Python REFRESH pings on port 19891).
-- Only the first game window gets this port; the others rely on the reply path above.
local server = socket.udp()
if server:setsockname('127.0.0.1', 19891) then
    server:settimeout(0) -- Non-blocking: never freezes or stutters the game frame
else
    server:close()
    server = nil
end

-- Re-send state this often so a viewer opened later picks up every window
-- and the SP timers / inventory count stay current.
local HEARTBEAT = 5
local last_send = os.time()

-- SP ability recast ids: 0 = SP1 (Mighty Strikes etc.), 254 = SP2 (Brazen Rush etc.)
local SP1_RECAST, SP2_RECAST = 0, 254

-- Bags you can equip from: inventory and wardrobes 1-8
local EQUIP_BAGS = { 0, 8, 10, 11, 12, 13, 14, 15, 16 }
local BAG_SHORT = { [0] = 'Inv', [8] = 'W1', [10] = 'W2', [11] = 'W3', [12] = 'W4',
                    [13] = 'W5', [14] = 'W6', [15] = 'W7', [16] = 'W8' }

-- Standard EquipViewer slot mapping
local slot_names = {
    [0] = 'main',       [1] = 'sub',        [2] = 'range',      [3] = 'ammo',
    [4] = 'head',       [5] = 'body',       [6] = 'hands',      [7] = 'legs',
    [8] = 'feet',       [9] = 'neck',       [10] = 'waist',     [11] = 'left_ear',
    [12] = 'right_ear', [13] = 'left_ring', [14] = 'right_ring', [15] = 'back'
}

-- EquipViewer's 4x4 visual layout positions:
-- Main, Sub, Range, Ammo
-- Head, Neck, LEar, REar
-- Body, Hands, LRing, RRing
-- Waist, Legs, Feet, Back
local visual_slots = { 0, 1, 2, 3, 4, 9, 11, 12, 5, 6, 13, 14, 15, 10, 7, 8 }

local current_equip = {}
local locked = {}          -- slot id -> true while we have it disabled in GearSwap (//gs disable <slot>)
for i = 0, 15 do
    current_equip[i] = { item_id = 0, count = 0, augs = nil }
end

-- Ensure icons directory exists inside RemoteEquip addon folder
local icons_dir = string.format('%sicons/', windower.addon_path)
if not windower.dir_exists(icons_dir) then
    windower.create_dir(icons_dir)
end

-- Extracts the 32x32 BMP from game DATs if missing
local function check_and_extract_icon(item_id)
    if item_id <= 0 or item_id == 65535 then return end
    local icon_path = string.format('%s%d.bmp', icons_dir, item_id)
    if not windower.file_exists(icon_path) then
        pcall(function()
            icon_extractor.item_by_id(item_id, icon_path)
        end)
    end
end

-- Sends equipment array over UDP
local function send_state()
    local player = windower.ffxi.get_player()
    if not player or not player.name then return end

    local entries = {}
    local augs = {}
    for _, slot_id in ipairs(visual_slots) do
        local slot = current_equip[slot_id]
        table.insert(entries, string.format('%d:%d', slot.item_id, slot.count))
        augs[#augs + 1] = aug_text(slot.augs)
    end

    -- SP recasts in whole seconds (0 = ready)
    local recasts = windower.ffxi.get_ability_recasts() or {}
    local sp1 = math.floor(recasts[SP1_RECAST] or 0)
    local sp2 = math.floor(recasts[SP2_RECAST] or 0)

    -- Main inventory fill
    local bag = windower.ffxi.get_bag_info(0) or {}
    local inv_count, inv_max = bag.count or 0, bag.max or 0

    -- Job/sub, e.g. "WAR/SAM" (no sub shows just "WAR")
    local job = player.main_job or ''
    if player.sub_job and player.sub_job ~= '' then
        job = job .. '/' .. player.sub_job
    end

    -- Gil on hand
    local items = windower.ffxi.get_items() or {}
    local gil = items.gil or 0

    -- visual indexes of the slots locked in GearSwap
    local locks = {}
    for vis, slot_id in ipairs(visual_slots) do
        if locked[slot_id] then locks[#locks + 1] = tostring(vis - 1) end
    end

    -- name|gear|sp1,sp2|count,max|job|gil|augments (per slot: \2 between slots, \1 between lines)|locked
    local payload = string.format('%s|%s|%d,%d|%d,%d|%s|%d|%s|%s', player.name, table.concat(entries, ','),
        sp1, sp2, inv_count, inv_max, job, gil, table.concat(augs, '\2'), table.concat(locks, ','))
    udp:send(payload)
    last_send = os.time()
end

-- Reads active equipment from memory and triggers extractions
local function refresh_all()
    local eq = windower.ffxi.get_items('equipment')
    if not eq then return end

    for slot_id = 0, 15 do
        local s_name = slot_names[slot_id]
        local bag = eq[string.format('%s_bag', s_name)]
        local idx = eq[s_name]

        if idx and idx > 0 then
            local item_data = windower.ffxi.get_items(bag, idx)
            local item_id = item_data and item_data.id or 0
            current_equip[slot_id].item_id = item_id
            current_equip[slot_id].count = item_data and item_data.count or 1
            current_equip[slot_id].augs = augments_of(item_data)

            check_and_extract_icon(item_id)
        else
            current_equip[slot_id].item_id = 0
            current_equip[slot_id].count = 0
            current_equip[slot_id].augs = nil
        end
    end
    send_state()
end

-- ── Click-to-equip ──────────────────────────────────────────────────────────

local schedule_refresh -- defined below

-- resources turns item.slots / item.jobs into Sets; fall back to raw bit fields
local function has_flag(field, n)
    if type(field) == 'table' then
        return field[n] ~= nil and field[n] ~= false
    elseif type(field) == 'number' then
        return math.floor(field / 2 ^ n) % 2 == 1
    end
    return false
end

-- Viewer asked "LIST <visual index>": reply with everything this job can wear
-- in that slot from inventory + wardrobes.
-- Reply: "#LIST|name|visual index|" then one item per line:
--   item_id <tab> bag <tab> bag index <tab> equipped(0/1) <tab> bag label <tab> item name
local function send_list(vis)
    if not vis then return end
    local slot_id = visual_slots[vis + 1]
    local player = windower.ffxi.get_player()
    if not slot_id or not player then return end

    local job_id, job_lvl = player.main_job_id, player.main_job_level or 99
    local rows = {}
    for _, bag in ipairs(EQUIP_BAGS) do
        local info = windower.ffxi.get_bag_info(bag)
        if info and info.enabled then
            local items = windower.ffxi.get_items(bag)
            for i = 1, (info.max or 80) do
                local it = items and items[i]
                local item = it and it.id and it.id > 0 and res.items[it.id]
                if item and has_flag(item.slots, slot_id) and has_flag(item.jobs, job_id)
                        and (item.level or 1) <= job_lvl then
                    local equipped = (it.status == 5) and 1 or 0
                    rows[#rows + 1] = { item.en, string.format('%d\t%d\t%d\t%d\t%s\t%s\t%s',
                        it.id, bag, i, equipped, BAG_SHORT[bag] or tostring(bag), item.en, aug_text(augments_of(it))) }
                    check_and_extract_icon(it.id)
                end
            end
        end
    end

    table.sort(rows, function(a, b) return a[1] < b[1] end)
    local lines = {}
    for _, r in ipairs(rows) do lines[#lines + 1] = r[2] end
    udp:send(string.format('#LIST|%s|%d|%s', player.name, vis, table.concat(lines, '\n')))
end

-- Viewer asked "EQUIP <visual index> <bag> <bag index>"
local function do_equip(vis, bag, index)
    if not vis or not bag or not index then return end
    local slot_id = visual_slots[vis + 1]
    if not slot_id then return end
    windower.ffxi.set_equip(index, slot_id, bag)
    schedule_refresh(0.5)
end

local function handle_viewer_msg(msg)
    if not msg then return false end
    if msg:find('REFRESH') then return true end
    local cmd, a, b, c = msg:match('^(%u+)%s*(%d*)%s*(%d*)%s*(%d*)')
    if cmd == 'LIST' then
        send_list(tonumber(a))
    elseif cmd == 'EQUIP' then
        do_equip(tonumber(a), tonumber(b), tonumber(c))
    elseif cmd == 'LOCK' or cmd == 'UNLOCK' then
        -- right-click menu: //gs disable <slot> / //gs enable <slot>
        local slot_id = visual_slots[(tonumber(a) or -1) + 1]
        if slot_id then
            windower.send_command('gs ' .. (cmd == 'LOCK' and 'disable ' or 'enable ') .. slot_names[slot_id])
            locked[slot_id] = (cmd == 'LOCK') or nil
            schedule_refresh(0.3)
        end
    end
    return false
end

-- Debounce timer to prevent burst packets from spamming UDP
local refresh_pending = false
schedule_refresh = function(delay)
    if refresh_pending then return end
    refresh_pending = true
    coroutine.schedule(function()
        refresh_pending = false
        refresh_all()
    end, delay or 0.25)
end

-- Listen for viewer messages on prerender frame tick
windower.register_event('prerender', function()
    local want_refresh = false
    if server then
        local msg = server:receive()
        if msg and msg:find('REFRESH') then want_refresh = true end
    end
    if handle_viewer_msg(udp:receive()) then want_refresh = true end

    if want_refresh then
        refresh_all()
    elseif os.time() - last_send >= HEARTBEAT and windower.ffxi.get_info().logged_in then
        send_state()
    end
end)

-- Packet listeners
windower.register_event('incoming chunk', function(id, original)
    -- 0x050 equip, 0x01E/0x01F/0x020 item updates, 0x01C bag sizes, 0x01B job info
    if id == 0x050 or id == 0x020 or id == 0x01F or id == 0x01E or id == 0x01C or id == 0x01B then
        schedule_refresh(0.25)
    elseif id == 0x00A then -- Finish Zone
        schedule_refresh(1.5)
    end
end)

windower.register_event('outgoing chunk', function(id)
    if id == 0x100 then -- Job change request
        for i = 0, 15 do
            current_equip[i].item_id = 0
            current_equip[i].count = 0
        end
        send_state()
    end
end)

windower.register_event('login', function()
    schedule_refresh(2.0)
end)

windower.register_event('load', function()
    if windower.ffxi.get_info().logged_in then
        schedule_refresh(0.5)
    end
end)

windower.register_event('unload', function()
    if server then
        server:close()
    end
    if udp then
        udp:close()
    end
end)

windower.register_event('addon command', function(cmd, ...)
    cmd = cmd and cmd:lower() or ''
    if cmd == 'refresh' then
        refresh_all()
    end
end)
