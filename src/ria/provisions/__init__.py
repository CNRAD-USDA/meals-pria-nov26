"""RIA provisions (one module per section with monetized costs)."""

from .qualitative import Qualitative
from .s01_grains_added_sugars import Section as S01
from .s05_fried_foods import Section as S05
from .s06_smart_snacks import Section as S06
from .s07_protein import Section as S07
from .s08_juice import Section as S08
from .s10_vegetables_for_grains import Section as S10
from .s11_whole_grains import Section as S11
from .s13_buy_american import Section as S13

# Section 10 runs after Section 11: it offsets part of Section 11's food cost.
PROVISIONS = [S01(), S05(), S06(), S07(), S08(), S11(), S10(), S13(), Qualitative()]
