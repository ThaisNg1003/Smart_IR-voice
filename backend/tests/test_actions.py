"""Lập kế hoạch thao tác cho điều hòa học theo mã trạng thái (temp_<n> = "Bật n°C")."""
import pytest

from irhub import actions as a

AC = {'id': 1, 'type': 'ac'}


def st(**kw):
    s = a.fresh_state('ac')
    s.update(kw)
    return s


def test_direct_temperature_key_is_one_press_and_turns_on():
    p = a.plan(AC, st(power=0, temp=25), {'power', 'temp_24'}, 'temp', 24, power_on=True)
    assert p.steps == [('temp_24', {'temp': 24, 'power': 1})]      # không phát Nguồn trước: mã trạng thái đã kèm bật


def test_direct_temperature_preferred_over_relative_steps():
    p = a.plan(AC, st(power=1, temp=28), {'temp_up', 'temp_down', 'temp_22'}, 'temp', 22)
    assert [k for k, _ in p.steps] == ['temp_22']


def test_direct_temperature_same_value_and_on_sends_nothing():
    assert a.plan(AC, st(power=1, temp=24), {'temp_24'}, 'temp', 24).steps == []
    assert a.plan(AC, st(power=0, temp=24), {'temp_24'}, 'temp', 24).steps == [('temp_24', {'temp': 24, 'power': 1})]


def test_missing_direct_temperature_asks_for_that_temperature():
    with pytest.raises(a.MissingKey) as e:
        a.plan(AC, st(power=1, temp=24), {'power', 'temp_24', 'temp_26'}, 'temp', 25)
    assert (e.value.key, e.value.label) == ('temp_25', 'Bật 25°C')


def test_relative_keys_still_work_without_direct_keys():
    p = a.plan(AC, st(power=1, temp=25), {'temp_down'}, 'temp', 23)
    assert [k for k, _ in p.steps] == ['temp_down', 'temp_down']


def test_key_effect_of_direct_temperature():
    assert a.key_effect('temp_19', st(power=0, temp=25), 'ac') == {'temp': 19, 'power': 1}
    assert a.direct_temp('temp_31') is None and a.direct_temp('temp_up') is None
    assert a.KEY_LABELS['temp_16'] == 'Bật 16°C' and a.KEY_LABELS['temp_30'] == 'Bật 30°C'
