import unittest
from app.riot_pacing import (Pace, next_pace, KNOWN_SUCCESSES,
                             KNOWN_QUIET_SECONDS, UNCERTAIN_SUCCESSES,
                             UNCERTAIN_QUIET_SECONDS)


def step(old, *, now=10000, floor=1.3, learned=0, clean=True,
         pressure=False, adaptive=False, uncertain=False, allow=False):
    return next_pace(old, now=now, floor=floor, learned=learned,
                     clean=clean, pressure=pressure, adaptive=adaptive,
                     uncertain=uncertain, allow_unadvertised_recovery=allow)


class RiotPaceRecoveryTests(unittest.TestCase):
    def test_confirmed_floor_and_quiet_window(self):
        old=Pace(10,2.1,KNOWN_SUCCESSES-1,1000,1000)
        self.assertEqual(step(old,now=1000+KNOWN_QUIET_SECONDS-1).spacing,10)
        decayed=step(old,now=1000+KNOWN_QUIET_SECONDS)
        self.assertAlmostEqual(decayed.spacing,9)
        self.assertEqual(decayed.clean_successes,0)
        self.assertEqual(decayed.last_recovery_at,1000+KNOWN_QUIET_SECONDS)
        self.assertEqual(step(Pace(2.2,2.1,KNOWN_SUCCESSES-1,0,0)).spacing,2.1)
        raised=step(old,learned=12)
        self.assertEqual((raised.spacing,raised.advertised),(12,12))

    def test_unknown_service_conservative_recovery(self):
        old=Pace(10,0,UNCERTAIN_SUCCESSES-1,1000,1000)
        self.assertEqual(step(old,now=1000+UNCERTAIN_QUIET_SECONDS-1,uncertain=True,allow=True).spacing,10)
        self.assertEqual(step(old,now=1000+UNCERTAIN_QUIET_SECONDS,uncertain=True).spacing,10)
        decayed=step(old,now=1000+UNCERTAIN_QUIET_SECONDS,uncertain=True,allow=True)
        self.assertEqual(decayed.spacing,9)
        self.assertEqual(step(Pace(2.7,0,UNCERTAIN_SUCCESSES-1,0,0),uncertain=True,allow=True).spacing,2.6)
        self.assertEqual(step(Pace(10,2.1,KNOWN_SUCCESSES-1,0,0),uncertain=True).spacing,10)

    def test_error_and_saturation_restart_clean_streak(self):
        old=Pace(8,2.1,UNCERTAIN_SUCCESSES-1,0,0)
        error=step(old,clean=False)
        self.assertEqual((error.spacing,error.clean_successes),(8,0))
        saturated=step(old,pressure=True,clean=False)
        self.assertEqual((saturated.spacing,saturated.clean_successes,saturated.last_pressure_at),(8,0,10000))
        limited=step(old,pressure=True,adaptive=True,clean=False)
        self.assertAlmostEqual(limited.spacing,9.2)
        self.assertEqual((limited.clean_successes,limited.last_pressure_at),(0,10000))
        self.assertEqual(step(Pace(9.9,0),pressure=True,adaptive=True,clean=False).spacing,10)
        self.assertEqual(step(Pace(12,12),pressure=True,adaptive=True,clean=False).spacing,12)

    def test_advertised_limit_never_falls_on_missing_or_less_restrictive_header(self):
        old=Pace(10,6,KNOWN_SUCCESSES-1,0,0)
        new=step(old,learned=2)
        self.assertEqual(new.advertised,6)
        self.assertEqual(step(Pace(6.1,6,KNOWN_SUCCESSES-1,0,0)).spacing,6)
        low=step(Pace(0.21,0.21,KNOWN_SUCCESSES-1,0,0))
        self.assertEqual(low.spacing,0.21) # shared gate still enforces 1.3 sec
        self.assertEqual(step(Pace(10,0,200,0,0)).spacing,10)
