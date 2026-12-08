"""Write the plugin's example build, tools/example/bc_example.xml: a plain level 90 Marauder with a rare two-handed axe
and Cleave, made up for this plugin (no third-party build, no real character). doctor.py measures it and compares the
numbers with tools/example/expected.json, which proves the engine, LuaJIT and the paths in one run.

usage: python dev/make_example.py      then measure it and update expected.json:
       python plugins/buildcraft/tools/measure.py --raw <absolute path of bc_example.xml>
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'plugins', 'buildcraft', 'tools', 'example', 'bc_example.xml')

ITEMS = [
    ('Weapon 1', '''Rarity: RARE
Example Edge
Vaal Axe
Item Level: 84
Quality: 20
Sockets: R-R-R-R-R-R
LevelReq: 64
Implicits: 1
25% chance to Maim on Hit
Adds 25 to 50 Physical Damage
170% increased Physical Damage
15% increased Attack Speed
+35% to Global Critical Strike Multiplier'''),
    ('Body Armour', '''Rarity: RARE
Example Shell
Astral Plate
Item Level: 84
Quality: 20
LevelReq: 62
Implicits: 1
+10% to all Elemental Resistances
+110 to maximum Life
+45% to Fire Resistance
+45% to Cold Resistance
+45% to Lightning Resistance'''),
    ('Amulet', '''Rarity: RARE
Example Charm
Onyx Amulet
Item Level: 84
LevelReq: 60
Implicits: 1
+16 to all Attributes
+60 to Strength
+60 to Dexterity
+70 to maximum Life'''),
    ('Ring 1', '''Rarity: RARE
Example Loop
Two-Stone Ring
Item Level: 84
LevelReq: 60
Implicits: 1
+16% to Fire and Cold Resistances
+45% to Fire Resistance
+40 to Strength
+60 to maximum Life'''),
    ('Ring 2', '''Rarity: RARE
Example Band
Two-Stone Ring
Item Level: 84
LevelReq: 60
Implicits: 1
+16% to Cold and Lightning Resistances
+45% to Lightning Resistance
+30 to Strength
+60 to maximum Life'''),
    ('Belt', '''Rarity: RARE
Example Cord
Leather Belt
Item Level: 84
LevelReq: 60
Implicits: 1
+35 to maximum Life
+50 to Strength
+40% to Fire Resistance
+48% to Cold Resistance
+40% to Lightning Resistance'''),
]
GEMS = [('Cleave', 20, 20), ('Melee Physical Damage', 20, 20), ('Chance to Bleed', 20, 0), ('Impale', 20, 0),
        ('Brutality', 20, 0), ('Fortify', 20, 0)]       # support gems: PoB's nameSpec has no "Support"


def build():
    items = ''.join('<Item id="%d">\n%s\n</Item>\n' % (i, text) for i, (_, text) in enumerate(ITEMS, 1))
    slots = ''.join('<Slot name="%s" itemId="%d"/>\n' % (slot, i) for i, (slot, _) in enumerate(ITEMS, 1))
    gems = ''.join('<Gem nameSpec="%s" level="%d" quality="%d" enabled="true"/>\n' % g for g in GEMS)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<PathOfBuilding>\n'
            '<Build level="90" targetVersion="3_0" className="Marauder" ascendClassName="None" mainSocketGroup="1" '
            'characterLevelAutoMode="false" bandit="None" viewMode="CALCS"/>\n'
            '<Tree activeSpec="1">\n<Spec title="Default" treeVersion="3_30" classId="1" ascendClassId="0" nodes=""/>\n'
            '</Tree>\n'
            '<Skills activeSkillSet="1">\n<SkillSet id="1" title="Default">\n'
            '<Skill enabled="true" slot="Weapon 1" mainActiveSkill="1" includeInFullDPS="true">\n%s</Skill>\n'
            '</SkillSet>\n</Skills>\n'
            '<Items activeItemSet="1">\n%s<ItemSet id="1" title="Default">\n%s</ItemSet>\n</Items>\n'
            '<Config activeConfigSet="1">\n<ConfigSet id="1" title="Default">\n'
            '<Input name="enemyIsBoss" string="Pinnacle"/>\n</ConfigSet>\n</Config>\n'
            '</PathOfBuilding>\n' % (gems, items, slots))


if __name__ == '__main__':
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(build())
    print('wrote', os.path.normpath(OUT))
