"""Game UI sprites the honor badge draws that are not in the per-honor asset bundles.

Generated from the JP 7.1.0 client by tools/gen_honor_sprites.py (not hand edited):

- ``live_master_honor_star_1`` / ``_2``: lit / unlit live-master star, 18x18.
- ``number_0..9``: RankLive NumberView digits, 16x22 (``number_1`` 13x22).
- ``bonds_bg_base_{main,sub}``: ``degree_bgBase`` (borders 52/52) sliced to the slot width.
- ``bonds_bg_color_{main,sub}``: ``degree_bgColor`` (borders 59/7) sliced to slot/2 + 3.
- ``bonds_pattern_{main,sub}``: ``degree_bgTexture_{main,sub}``.
- ``bonds_mask_{main,sub}``: the stencil of ``mask_degree_main`` (borders 187/187) at slot size.
- ``bonds_sub_mask_{left,right}``: the sub slot's two ``mask_degree_sub`` stencils (103.5 wide,
  the right one rotated 180 degrees), at full sub-slot size.

Sliced sprites are sampled like the GPU does (bilinear at pixel centres along the sliced UVs);
stencil masks are binary (UI Mask clips alpha below 0.001). Embedded so no data deploy is needed.
"""

from __future__ import annotations

import base64
from functools import cache

from src.sekai.base.image_source import EmbeddedImageBytes, EncodedImageRef
from src.sekai.base.utils import get_encoded_image_ref

_SPRITES: dict[str, str] = {
    "live_master_honor_star_1": (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACqElEQVR4nI2TX0hTYRjGf9/RPG5sddaQoEa5iggiNMGw8iKhbgYR"
        "XUTdNC+szUiEAu0ioYgE8yKoLiKji4ZR5JU3Ylb01wgMK0IlMARx1dTNI+bcZu7twjOxNqMHPji85zm/87zv930qEGhhuURk6Vkp"
        "dQAIiEgH0GHVyCUtZ3Xxg/Ner/dJIHD0aGnp+kegLq3kBcjPBiwA4HIVtZw6VYXbnWTdOjs/fgxe/P59U7emOd7l6iBnIrvdcbO+"
        "fjWaVgR04PF0c+jQXgoKbCdXSpQF0nVbna7b6my24ySTL4BHAJSX96HrhTVKJVv/B3TZbnfcbGg4Qjo9QTz+wCoPAHDtGng8mxuU"
        "SrYqpdx/jMTvP+cxDLcvL892u6TEQ3W1z3p1jvRCn/WnVUARqO2geQmFnMRisa/Dw8PdqdSGOoB8w3D7iou33T57tgLwAG+Be8An"
        "CyjAPBAFGQS8+P0zwM4todDaM2/efIuDNOYbhvtwJl4sFsRY0/dXt2KtOSAFhAAnAH4/9PYerBORxnzTjHYahts3NrZncWi/VqHb"
        "C9FthTlGmmB8XAdiRCLzRCLzgDwEUMHgVZRSt5zO6drdJc/ZUTaIy+XAMJzWdPKWMJPmNOaEyehYMS97q4hGPe3pdPo68F4Fg1cz"
        "vl1KqcDWrZFan+/uEiwDmjSnic8ledpTQf/HyhkROQF05jqQH0TkdDjsbO7qqgHANGcAmEskiM8lefVq30T/x8p2EVkNdC5vOutA"
        "hsOOK+Gws/n+/WNLkNlEkpERL69fl3+2kmRJExGWL5drIRGP2x6MjrqYntjIeCzKbPwnPT370TTtzt/+FRNZGkilCpofPyvDNA36"
        "+8uYmnK1ZXYol7Juf0Yi0jT0ZSMDQ8ELQJuI3FjJ+09QBiYiTf/yZPQbvHQdMaiJAN4AAAAASUVORK5CYII="
    ),
    "live_master_honor_star_2": (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACVUlEQVR4nJWUX0hTURzHv7+7e7130qCt9RSCLBjBCBV7iGIQ1TJ7"
        "ER8GhmRlumsY9NZke+vB5p58MMvSCsQ5ECGQwgdnivVk/sN6UPBBBj7cgiVOYvN6f71scNVt2he+D+d3vudzfodzOBQIRFBCN5n1"
        "AJE4xsxjAEBEBYNCcYYetNvtAz7fXbhcrogso+SOR0C6noGuZ6AotnBr67WE3+9aCwb9MUk6pe7vZ6qJCGaX7EiWy/uqq21rbrd7"
        "M1/zes99leXyByfuSJLKWiSprKWhoeGLud7Y2LisKNb7REb0JKDnslze19l5O+5wOLYPh0Ohpg822+lmIiNKRGcOgHQ9AyJuUxQr"
        "ezzW+nD43mu3270FQMp5P2+n07kdjXYMV1aev24Yxm/DMCLMBpgNkKq+aJMkubOj49a8x+PZzC0uJQUAkslf9lhspnZjY2Ma4GfC"
        "IciJVVFxNhUM+qeI6AkACHt7mZeJRKLmfyB5jY7O1AIcBwBS1R4Q0SubzeKvqrr8rbn5ys9Ded082N3F39XVlQuTk5+8ySQlRFEY"
        "APCdVLUnn6khooDd7qjr7n4ULwbq7x+qX1zULjFzO4BBUbQAOHj9S8z8WNO0iVBoqKnQUXp7P95ZWNCWmZkADJrnjjxIZn6qadpE"
        "LDZ91Vyfm5urXF9f+QNwe6FNBGaG2aJogcUivJ2dnb+YSqWEbBZiNgtxfHypLpstGxFFC8wu2lFOPwC8GRmZ8gHA8PDnG+n0bpyZ"
        "3xfJg475jyJWq/VhDvIOwIq5C7PEUhQAXTs76a5jMgCAf6jY6UpAGhzcAAAAAElFTkSuQmCC"
    ),
    "number_0": (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAWCAYAAADJqhx8AAABO0lEQVR4nKWUsUoDQRCG/z1CuFa0sbo2hcWVvoKQB9AH8B20s7Oy"
        "CJbWWopdXkCxEisR0c4USlKZSvHms7mLm8meBDOwcDPzz8fsznAB0CqWrVQtqdMSX5e0J6mQlEt6knQlabSgBJoTgC5wAnyyaGPg"
        "1My6tVbAHEDAMFHobRjXxMUHwHQJwBTYTQEenfAoyp273K0H9JzglfmrKdFJD5iNse/e9joxmQvn96XfPShc8iYBeHZ+IUmZmQVJ"
        "m260b5KCKxg7P4+v8G9rAN8u3myo76IVMHHxjei7gaw5zWQGAF7iTAihTAC2HOBBklRVVTCzbTfjUT37DOjU+//hNKWZ6a9FOYxy"
        "A5e785so4MyJvszsPQEG2E8BBNzHgPp4u4xrPCDuJAUYAHmsD6T/iaWkHRc7TgnbAEvbD5WVWplVymBsAAAAAElFTkSuQmCC"
    ),
    "number_1": (
        "iVBORw0KGgoAAAANSUhEUgAAAA0AAAAWCAYAAAAb+hYkAAAAm0lEQVR4nN2UQQoCMQxF/5dRVy4GXHuGOZTH8iZeYcBTzLoLcSf9"
        "blS+xbaWYTYGQpP8PEKgLSWh1VbNBICuoO0SPdSgPYApqW1r0BnA2vKbi+lOA4DL88yaT6o25yb9ZA6NFp+KlKSXD5KOFkfzq/V9"
        "QO6HEjR7p3+Bsrc8xvh+aCTvJOdNWhTaeMLcHyGpT0oBAEgWoa91kngAEHZy4QAIMPMAAAAASUVORK5CYII="
    ),
    "number_2": (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAWCAYAAADJqhx8AAABOUlEQVR4nKWUPUoEQRCFX+2uYiaI4oZ7hAk8hYGBCmIgiCgewmRv"
        "YTDeYC9g4AHMdkPFwERQEBMTDZz5DJyF2pruUfDBY/qvvh6qira6rhVlZn1JVWsjod5fDnVpYGbmFwAkLUvakzSStCrpTdJM0nWL"
        "AERfAO+09QG8Aof+vICe8wSoGudUASeAAeYB+y54Dpg2joAqBZgEQOl+tUgAtgHrqsKZG88kXYX9oSQN3MJB893NALfC/GVehV7G"
        "vjJlVw66XCSSCDDGlTF6BRiGW70uCX3gPQDWgYdE4BQ4jRdGwAbwzE/XeZUxMAe4Tdxa5IIjYCcR/FuSF/rgyBe5rut7MzuPzWBm"
        "S83wRtKdpz0mEtelY2DhQRllOrBT/3+R5gNgzW+Y2VcmZlPSk6RPSTIgB+9n1hce22+A4bNgGdwXMgAAAABJRU5ErkJggg=="
    ),
    "number_3": (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAWCAYAAADJqhx8AAABQUlEQVR4nKWTMUsDQRCFvxMLixSJVYqABCwtIgQU8TdYHf6C9Gn9"
        "Bf6Js46InY1lOqMoaGEj6KUwtRBMKfcsbk82466J5MFwy+7M2zfvZhNJrIK1laqB9cBeDTgENoFtYAPIgSHw9itbkh+ppHeFMZV0"
        "Janh1/jFvUihxU2MwOJRUua+FkeWoGMSM823lhmCs+qsMvEJ2AU6QBd4MFbdAb3gbzA3xcK28dNCovAgZd6665RVGAEHixSMrWtF"
        "UXxI6tvcpQkccknHfm5oEgFuATmF9SRJGm6/DVxQTvDgPyb2jZKXRS2EIjckdUlzr3EPOHcRw9hbt/wWRoY99W5uSjrxzmYuar6J"
        "Q2DfY78EXoEJ5ZNuGSX3wJc10aqIYSapXSmwRp3+Ufgp6VrSjl8TG+UUaAJbwBR4pnxgE5sYI1ga37xIvjw18SVVAAAAAElFTkSu"
        "QmCC"
    ),
    "number_4": (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAWCAYAAADJqhx8AAAA+UlEQVR4nK2ULU5DQRSFv1PqEHQhiLcABFiCQ9cVzRqQBFUsC0Bh"
        "0BUVVZh2A91DUwwYDqLzyGSYeW+S15vc5P6euTOTc2WbITIa1A2MK2omif8NfAGH0W136ZX/y2NcM7at3LGSJsBzJvUTO11vMAfO"
        "++6XBZB0A0z7mrMAks6A15rm0gTzxL+vBgij3ybN604ASW4VeAdOgy45/MJJ0rMvTfCSFD50nZwCzIK2chcm6BUFMq2BJopvgF3k"
        "X0b2J7AK9nWJC00h3spFawxno20kvQEfSS4G/3sf21tJC6KAehjZJGx8ivNHWyg5SlftOpX2QS3A4Cv8Al3/l+lar5jHAAAAAElF"
        "TkSuQmCC"
    ),
    "number_5": (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAWCAYAAADJqhx8AAABOElEQVR4nKWUMUoEQRBFX4uBgqiBiGAggqBg0oFgYuABTATBC+wB"
        "DAy8g3iCPYhH0GBhBI1MFRFURFxYA5lvsN1S03TPLsyHgu6arj+/qqvaSaILZjpFA7NmvTgluQM+/3eSol3JoK7rrAVcxDirYLXx"
        "G+falP/kZC63RZRgFViCIXBciBk2dqYGT6YEN8bfaiUFv8AKcATsAh/AA3ALvJcUWNxLepM0Mr5R8J1ZBSWCSTiPcS60sgeqpFh3"
        "wCCs98KZiBdgPU2hJ6kvqQqWFqxKVJymKUyyXkJwKan7MFkCD/RDLXzm7H6WoSCvkrQlaS58P1Gz0STp0N4CQO5leWY8OAvAmvE/"
        "AttWQU5FCa+SdpRpJCT5zHVFfEu6lrQpaV5JI6XwwAGwAXwxnoNBSGkp+ACKBFPjD4k3H6UGpBaTAAAAAElFTkSuQmCC"
    ),
    "number_6": (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAWCAYAAADJqhx8AAABaUlEQVR4nI2UsUoDQRCGv9UgFldYClpYpLNQQbAR0ooK9mIh6BNY"
        "xlewE6sgFna+gIIQENOnDjZWoogQJBE5c/dbZE82cxvJD8Pe7sx8tzezey7Pc6ycc9NAJqmYl2IKTY31TKiKM3gNXzsD7DjnVvzy"
        "N9ABboE+JsHaqaRPSWme54PCJKWS+pLqYbxNbmgyncUAx5HAR0lXku4jvjULaJuALUmJ9yWSdgPfkd3BqkluqFybxEPnw/WKr+W6"
        "6c6FHxeBJf/8DNyV2ujHjUiLnzxg1s97QAuoA23bxmvzCe+Rotn6IOnvJM6ZtydACrwBL8AH8BP4z4uHAlBhVK/AHlAFFoBN4Cvw"
        "V4GDENA1gEuGBesFwEMTsxECOsY5MPMuwy6UVABaZn05FhxVcCisauYgNSVlGl6qVNK+zFE+MYDMJxWJmQFEb+ONAcQslbQ9DhDu"
        "JJbcDJMl4eT/exHVvBV68Dai/wAT6Re6iGW0XXEKzQAAAABJRU5ErkJggg=="
    ),
    "number_7": (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAWCAYAAADJqhx8AAAA6UlEQVR4nK1TOwrCQBB9KxaWegdLiy1FLC0tvYF2XsDC1lvYWXkC"
        "b2FOYCUIYiESUBHMszAhk2E3H+ODYWcyM2/fTnYNSdRBo1Y3gKbwOyrnk2bi9fqtIhO7USCKIqcJLEimCki+jTHpNsL3IAT+MAMj"
        "/sJU54Q/B2BFvAKwBJCZgc9mzGIt80XNVjUHuqaIIFAEtgrBSDVvXHV5BDvRHJIcViHoFZ09Md89mKh4670IDtYWyaPY/UGy71Pg"
        "+thV8i85c3IeYQzgKeK9Vz7KvYVzVYKBik91FRzykvI1arTj9QXg/gtBKXwAR7n3exBs/JQAAAAASUVORK5CYII="
    ),
    "number_8": (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAWCAYAAADJqhx8AAABLUlEQVR4nK2UMS8EURSFv3mr0ih0aiXJZKOVXYnCD5hKS+8HqPYP"
        "6FTKLf0AHToSkl1ZFVEoVCIKlQhH4T257rwRk3WSU8y955735t47U0hiGoSpqoGZhngJ9IH5qLkDroHzmlJS4qykZUljSa+q41nS"
        "RFLX1PwwWMwUNWEpZ3DkRIeSqsgzlxvmDF6MYGKvGXlj8o8p3mYKV9moOeHEXbMyuSrzerVX2Mg06ynSY90aBMO1jNhjU26MbYoT"
        "VpNBISkAPeDYtechbuAbsALMuXyRmhgkDdwJp5I6jhdOsyszxp5zH2QGtg+8m+cu/MPXGIAP4NbF9+JpljtAx2juge89KBu6fRCZ"
        "w4LcIm23GOOWMpuYTEa/FI4k9W1Nofw/seRr9haXwNgLmwz+jE8d9M2MMLapBQAAAABJRU5ErkJggg=="
    ),
    "number_9": (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAWCAYAAADJqhx8AAABMUlEQVR4nKVUsUoDQRB9KxYBfyCEQH7hCkuL+wA/wDLFgU2wE2zT"
        "2FqkvFrwDwQVEkiTIqBdsE6ZRosUafZZuHfsvZ0VIQ+GY2ffvJ2dmVtHEsfg5KhoAKcZ/yWAIlp/AngB8J0wScZ2Q/IQTLEleS38"
        "jsDMCLIwswQuSO6E+E6yDt8Yu8DvCDwI6U5SrWT/VQWWQuiLAIxMhiTbNvaltl9GZ9ayPgfyczDM+BNOI/AomzW6c1AFizGIa1Cm"
        "3Wo7kcO9977NYAFgaqRZGL4GewDJJJYk58ZptdHKK+998i8sgunpH0YN9s45M4PSmAFrDs7iIhYhzaZwhQSPJfiJMol6P5J8DqIb"
        "8R9IjlTASjGH2zg7vWf9R+CW5ET4cLTfxApAD8AIv6/QCsCbRcwJ/Bs/JBjElWyuIEsAAAAASUVORK5CYII="
    ),
    "bonds_bg_base_main": (
        "iVBORw0KGgoAAAANSUhEUgAAAXwAAABQCAYAAAAa/s4zAAAGOUlEQVR42u3dXYhc5R3H8e8zSg16kdJeGERJlCo1iGxipL6BAYWU"
        "BkQrSKpeSEXjC0FbIkYjkRZEoVVIS1uLbxdKTRHTgiIoYgMqLopmJYIr8SWY+hJQIxhw9WL+XsyMrJPN7p4z55lzNvP9wGGzbM7Z"
        "mf9/+M2zzznznAS0ACKijSRputT3fSzIJ5FSq/dkWgsg7BcDY8DpwEndf/8YWAIc62tSUia9gJ/qfv0Q+LL7/STwJrAHmAA+bXro"
        "p4jGvmGtBtYCvwKWz6MhkpR7hD+bSeAJYBx4ppFPpkGBfxRwAnAr8OvuqB7giHm+A0tSnYE/3XvAv7rbpIH/Q2uALcA5swR48rUn"
        "aQEaB7YC20Y98NcBG7pBP9eI3cCXtFBNAXsiYnNKafuoBf5qOlM3Z9E5+YqBL2lEvAisB94ehcDfBNwJLDrEzw18SaPgLuCOBRn4"
        "EZFmCuyUvs/pnwGPA6vssyQB8CpwOZ2TvIdN4F8JPGpvJWlGa4Dncv+S1hCeyEbDXpJm9Sxwb+5fcmTWPx9SepzOlTiSpNn9ns4M"
        "ycZsmVzhlM5MYX8xhz45K0k62MPA1TkOnGVKZ1rYS5KK+S3wUKMDP6XU226mM42zyNG9JJUO/c2VD8Yrvg7/CuAxeyVJlbgE+G8T"
        "A38pnWVCJUnVWU5Fn8qtcg7/CfsiSZV7Eji6SYG/BTjTvkhS5U4F/ljFgaqY0jkf2GFPJCmrgad2qhjh320fJCm7vw96gEEDfx1w"
        "tn2QpOxWAdcNcoBBp3Q+AJbZB0kaiglgRR0j/HWGvSQN1RjwyzpG+C8B51p/SRqqN4Azhhn4pwG7rLskDV9ErEwp7QYOFNmv7JTO"
        "7yy5JNUjpXRDN+xbfVuWEf7nwE8suyTV4hPguBlCvl31CH+1YS9JtYjutoTOh16jb6PqwL/ImktS7QpncZnAX2udJal2hbO4yBx+"
        "KyIWp5S+sM6SVIv+wD5ijp+XHuG3U0rnWW9Jqk3qDtRTRCTgAjLO4Z9svSWpMU4p8p9bOQ8uScrq9JyBv9T6SlIzREShTC4a+Mdb"
        "YklqhpTSspyBv8QSS1JjFMrkoksrtOmcJZYk1SwiSCnNO5NblkySRkPRwA9LJknNUGBwXyrwpyyxJDVGoUwuGvguqyBJzVEok4sG"
        "/n7rK0mNUSiTCwV+u93+yPpKUmPsyxb4KaX/W19Jaoy92QIfeM/6SlJjvJtzhP+K9ZWkxng55wj/fesrSY2wH9idM/D3Am/h9fiS"
        "VLe9QKHzqmWWVhgHFvW+iQgKrscjSRrc/4ruUCbw/22dJal2Tw8j8CcAr8eXpPp8DLw2jMD/DNhuvSWpNo9S4lxq2eWR/wF8a80l"
        "qRYvAN8U3SkNcMJ1JzDW27/oMp2SpMK+At4Bziyz8yA3QPkT0E4pGfaSNBzHAJvK7pwGvKRyHPiFPZCkodgJrCy786C3OPyL9Zek"
        "obllkJ1TBR+aehk4xz5IUlavA6sGOUAVNzG/zj5IUnYbBz1AFYG/C/izvZCkbO6JiB2DHqTMlE7/m0Qb+BGdE7gr7IskVWYKmIiI"
        "s3uZDZBSKjUXX1XgA5xC5/pQSVJ1gb8iIiarCPwyUzrRt6Xuthu41P5IUjUi4tppYT+wVsWP7z/A32yTJA3sdjpr5lSmzJTOfD5W"
        "+1fgRvslSYXtB54CroqDA3roUzrzscGRviSV8hRwVY4Dp8x3q/oncK39k6R5uR+4PtfBW5kf/HrgGnsoSXO6LWfYAxyZ+xlExIPd"
        "1TQfsJ+SNKPfANty/5LcUzpMWy9/DHgEGLO3kgTAJHBJ92t2uad0mLZe/gSdT+I+Yo8ljbhPgXuAU4cV9kMZ4R/CGHAfnbX0j7b3"
        "kkbINmBrRIwP++ZRdQV+z2XATbi8sqTD2xSwh86J2R0R8SUM/9awdQd+z4XAHwx+SYehcWArsK0/b0c18AGOAk6gc7/GS4HFvcfo"
        "60XSArMHeB54qBv4jdCkwO/pnUi+AFgDrAV+7utHUsO9D2wHno2I5+sYwc8Z+EArItoNDPx+q4HlwGnAicAy4KfdTZJyOwB8DewD"
        "PgD2RcQ7EfFWSulV4IuDArZBgZ9SaqVewDYo9Oe6VHTWx9nAv1gkHSb6A3yuvGlK4KeUWgDfAWDPmoFU7lDgAAAAAElFTkSuQmCC"
    ),
    "bonds_bg_color_main": (
        "iVBORw0KGgoAAAANSUhEUgAAAMEAAABQCAYAAACgeBF6AAADsUlEQVR42u2dTYhVZRjHf++MNH6BFcgoMn4xMYJBQSGVDiEjKESt"
        "kj43LSM3rloEmdgiItwELi03CtIuaOFCF4Wjs3QjKSUhLrUggiCcp8U9xZkbpc39Omee3w8O9y4uzPB/3999nvecc99TgDEqImIR"
        "kWSsapEAs8AM8BSwE9gKPA5s7vpccVjlIShLJGigAOuBHcDLwH7gwH98NhxP6akSNEiACWAKeLea/E84PDLUdmiEjAPPAkeB13op"
        "ayJtlOB54AQw51BIJgkmgLXAOeA5YIPDIKNkbMhtzwbgbeAWcFABpAmUiIGfXFlde/8NnbM9IiOf+8OuBE8D1xVAsrZD7wDzwHbj"
        "lowSfAScMmZpMoM8O3Qc+NCIJWslUABpzwq5j2eH1lSvrwOnjVaaPvcHJcGTwIL5Spsk6Gc7NAacNVvJuiaYBL4Gpo1UMkqwDjiM"
        "F8Ik8cJ4EviJzo1xIinXBF8qgKRthyLiDWCfMUrmdmiezm8CRFK2Q3MKIJnboUeAY8YnmduhaeCm8Unmduj9+voY9/6RhJXgLp3d"
        "36gJ4NYn0spKsJzfE7wIPOa3v2ReGL9ibJJdgpeMTbKuCcYjYl0p5ZcH9VgiK3VNcL+U8oyTXbK3Q7uNTLJLsMvIJLsEM0Ym2SXY"
        "aGSSXYJNRiYrjf9728QfNOPpNiI9z/3lVgKR9O2Q9wtJegl+NzLJLsE9I5PsEvxsZJJagoiwEkhuCUopN4xMsrdD3xuZZJfgipFJ"
        "dgluG5lkl+AOcA34zegkqwQAF+g8k0AkpwQRccHYZCWx3M23vIdIWj/3e2mHiIjPzFCyV4KdwA/GJ2krAfAjcNkcJeXCuMZx45Ps"
        "EswD3xmhZJbgV+CEEUpmCaBz4ewrY5RWr5D78DDvLcDV6lWkNXO/X5UAOvcTfWKmkqkS1MVZrL2/COznn1eT3cVaGl0JepWgW4RQ"
        "AsnQDkXXUapjPCJeMFtpG33dga6UsgC8ZaySVoKK88AHRiuZJQD4FDhlvLJSJYh/Oe53HUeAj41YGr9C7sPFsgdxBPjcqKVpc3+Y"
        "EgDsA74Aps1emibBsJ5PcBN4Fbhk9pKxHermTeAkMGn8MgoiglLKSJ9UcxbYC5xxOCRrJagzCxwD5hwKGUYF+Hvij7gS1PkWOFAd"
        "8w6TZKwEdSaAKeA94BCwy+HxG3tgE79WCQowFhGLDcvhUWB7JcNcVSlECQYnQfWHFxuezV5gBthTCbKpkmWb00YJ+iJBS0T4639e"
        "kpnTRnrhT4xa1wEvSO45AAAAAElFTkSuQmCC"
    ),
    "bonds_pattern_main": (
        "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"
        "zqNEbZ9JdgkAAAAASUVORK5CYII="
    ),
    "bonds_mask_main": (
        "iVBORw0KGgoAAAANSUhEUgAAAXwAAABQCAYAAAAa/s4zAAAB2ElEQVR42u3ZQZLCMAxFQaz739mzn2XKsRSp+wLYUPX4hN8PgBHW"
        "Vw66994+LqBkSNf6REvLHlLgAV8AzYMv9IDwNw++0APC3zz4Qg8If/PgCz0g/M2DL/QAOeEPsQfIcbuJ0fViAKKfEHyxB8hv5Opw"
        "CYAu3nyu/9rCF3uAWu0Mby/ADK8E37oHqNfQ+MpBAUS/UPDFHqBuU6PqwQA421Z/2gIMcST41j1A/ZVv4QNY+NY9QKeVH9kHAOBO"
        "cz3SARhC8AEE/92fFgDcba+FD2DhW/cAnVa+hQ9g4QMg+AD0D77n9wD5nrTYwgew8AEQfAAEHwDBB0DwARB8AAQfAMEHQPABBB8A"
        "wQdA8AEQfAAEHwDBB0DwAbgX/LXW8rYB5HrSYgsfwMIHQPABmBF8z/EB8jxtsIUPYOFb+QBd1r2FD2DhAyD4h35aAHC3uZF9AADu"
        "tNYjHYAhjgTfygeove4tfAAL38oH6LTujy980Qeo29SofkAAsS8afNEHqNlQf9oCDPFa8K18gFrtvBLlvff2MQLkjuTochEAsS8Q"
        "fNEHyG9jdL0YgNj/e72si3quDwj95dfNvrjwA0I/JPjCDwj9sOALPyD0w4Iv/IDQDwu+LwBA4AHggT/PZ6yOWw+3tAAAAABJRU5E"
        "rkJggg=="
    ),
    "bonds_bg_base_sub": (
        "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"
    ),
    "bonds_bg_color_sub": (
        "iVBORw0KGgoAAAANSUhEUgAAAF0AAABQCAYAAAB773kdAAADNUlEQVR42u3dO2gUURTG8f/diK8IUUESEV8hEkFBQRE1CSIJGBCt"
        "FJ+NpZjGykJQgxYiYiNY+mgiiJ1gkUILxWhKG9GgIpLSB4ggSDwWMwuzC3mw2Tk7s/N9MGyKXVh+c3Lmzt2ZOwEoEcfM/qGkngU5"
        "Au8DuoFtQCewDlgJrK56X8jo9w8V6BkEXwZsBA4B+4GBGd5ruav0DIEvAtYCZ2PsTU3fXhqYFmAncB44Np9/W6HPLXuAq0B/IQ+k"
        "zm1kKfAQ2A20FW30UnJuI23AaeAzcKCI4ADBLPWD/+LE30/j0Ughrb0rfTvwrsDg7u3lDDAGbBC3D/oV4I6Y/UYvw8AlEftVusCd"
        "Ri9L4tfjwF3RTj96qTf6VmBcvn5DxhIwIlu/nt4OPAG6ROqD3goc1YmP74G0HfhCNJGlOPX0+wJ3bC9mdgLoFaNvexkjmhNXnNpL"
        "v8B928tC4LL4fNtLFzAhPt/2ciF5PCWH157ksdK/EV1dRQI8iHNulV7LfPo+YIWq2/dAelhs/ugHxebX01vMrDWE8HO2nqXUr6dP"
        "hRB2CNe/vWwRmT/6ZpH5o3eLzB99lcj80TtE5j8N8Jds3L2R6yFjSRbZby+ab2kA+h+R+aN/F5k/+g+ROaObmSrdGz2E8EFk/u3l"
        "vcj80V+LzB/9q8j80SeBt8Bv0fmhA4wSXZOueKGb2ajY5pdaLzbSHEwN1vNpL5jZTRn6V3on8FF8jpUOfAJeydFv9FLOsPj80ceA"
        "lyL0Rf9FtOiZ4ohePlF6LEaf0Usya4A38auS4uglmUngukzTrfTkjkouGfuMaH0Am24Pq9Lrg14Nb0JPp71Y1RbircXM9so2/dFL"
        "5a4MYRw4JVZH9DiPgIui9UUHuIHWY6wruk2zTVVtQ8A1EadzcjRbhoDbok5nicCZ0gvco9gLq7lfnz4BHAGeq+D9Kj2Zk8AtogXX"
        "ChEzI4TQ0DsxRoAe4IEqvTHpI1ohqb9ZKzxx4piZe45eED04aoDolyhVunPKD5c6BwySo7uz52KYrPQAlDL4GLXlRI9zGIxbz0DT"
        "occfzPoDA3uIbpPfFe+QjnjnrM8tek7gK04yEtMSucp/hJvXATJ0fLAAAAAASUVORK5CYII="
    ),
    "bonds_pattern_sub": (
        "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"
    ),
    "bonds_mask_sub": (
        "iVBORw0KGgoAAAANSUhEUgAAALQAAABQCAYAAACwGF+mAAABRklEQVR42u3X0Y3DMAxEwZD996x0EDiwYJPUTAH34bxbUJ8PDBK7"
        "/+Baa/msXA4wIkoGLWQqhJ1ipoJdDaWYmRR1iplJUaeYmRR1iplJUadPxyT51H8OPNGahebchbbOVF/pFDOTonZycPajENoH7dyg"
        "y9lhoTlroa0znVbaQuNRCIKGt4N2P9PtjrbQODlA0PBm0O5nOt7RFhonBwgaBA2CRtAgaBA0CBoEjaBB0CBoEDQIGkGDoEHQIGgQ"
        "NIIGQYOgQdAgaAQNggZBg6DhStARET4PFf1q00Lj5ABBw9tBu6PpdD9baJwcIGioErQ7mi73s4XmzJPDStNhnS00HoUwImhnB9XP"
        "jb8XWtRUjtnJgRvaSlN1nS00FtpKU3Wdby20qKkW8+2TQ9RUinnLDS1qqsS87VEoaqo0tD3Etdby82AMYYMvBzJsmlV/dgQAAAAA"
        "SUVORK5CYII="
    ),
    "bonds_sub_mask_left": (
        "iVBORw0KGgoAAAANSUhEUgAAALQAAABQCAYAAACwGF+mAAABIElEQVR42u3dwQ3CUAwFwRjRf8vhRAlfmM1MBVG0PDknrgsA4LjZ"
        "/oD3fd+JFz0zcjvvLWAELWIELWSiQQuZU15ixkILmScvtJjJBC1mMkGLmUzQYiYTtJjJBC1mMkGLmUzQYib9UQh/G7R1JhO0mHFy"
        "wMagrTMWGjYGbZ2x0CBoOBy0cwMLDYIGQSNo9zMWGgQNggZBI2gQNAgaBA2CRtAgaBA0CBoEjaBB0CBo+FXQMzNeGxYaBA2CRtDu"
        "aCw0CBpWBu3swELD5qCtNBYaNgdtpckttKhxcsDmoK00uYUWNbmTQ9TkbmhRk/soFDWpoEVNLmhRkwta1OSC/kYtbDJBW2uSQVtr"
        "ckELm2NNbXug6n+J++E+NOhq4IIGAMj4AEcUXKBwQJcCAAAAAElFTkSuQmCC"
    ),
    "bonds_sub_mask_right": (
        "iVBORw0KGgoAAAANSUhEUgAAALQAAABQCAYAAACwGF+mAAABHUlEQVR42u3d2QkDMRAFQck4/5TlHMweQ1MVwtJ6zN+uBQBwu+0T"
        "POOccxLB7L0FTSbo6YELWtCpuD9S48pH+/bDFTSpsAVN6swSNKm1FjSptRY0qagFTSpqQZOKWtCkohY0qagFTSpqQZOKWtCkCJrU"
        "SguaVNSCxskBU1da0FhomLrSgsZCg6DhgbND0FhoEDQIGne0oLHQIGgQNAgaBI2gQdAgaBA0CBpBg6BB0CBoEDSCBkHDVf75d7ig"
        "sdAgaBA07mdBY6FB0DDq3BA0FhqmrrOgsdAwdZ0FTSpmQePkgKnrLGhSMQuaVMyCJhWzoEnFLGhSMQuaVMyCJhXzWmt9fWoKIVto"
        "cjFbaDIhC5pUyIImE7GgyQQMAPCCH7WMYJisAUDFAAAAAElFTkSuQmCC"
    ),
}


@cache
def honor_ui_sprite(name: str) -> EncodedImageRef:
    """One embedded sprite as an encoded image reference (decoded lazily by the backend)."""

    probed = get_encoded_image_ref(base64.b64decode(_SPRITES[name]))
    return EncodedImageRef(EmbeddedImageBytes(probed.data, f"honor.{name}"), probed.size, probed.mode)
