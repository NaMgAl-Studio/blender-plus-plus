use crate::EditError;
use serde::{Deserialize, Serialize};
use std::{cmp::Ordering, fmt, str::FromStr};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(try_from = "Parts", into = "Parts")]
pub struct Time {
    num: i64,
    den: i64,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Parts {
    num: i64,
    den: i64,
}

impl TryFrom<Parts> for Time {
    type Error = EditError;

    fn try_from(parts: Parts) -> Result<Self, Self::Error> {
        Self::new(parts.num, parts.den)
    }
}

impl From<Time> for Parts {
    fn from(time: Time) -> Self {
        Self {
            num: time.num,
            den: time.den,
        }
    }
}

impl Time {
    pub const ZERO: Self = Self { num: 0, den: 1 };

    pub(crate) fn rounded_millis(self) -> i64 {
        let den = i128::from(self.den);
        (i128::from(self.num) * 1000 + den / 2).div_euclid(den) as i64
    }

    pub fn new(num: i64, den: i64) -> Result<Self, EditError> {
        Self::reduce(i128::from(num), i128::from(den))
    }

    fn reduce(num: i128, den: i128) -> Result<Self, EditError> {
        if den <= 0 || num.abs() > den * 32_000_000 {
            return Err(EditError::Time);
        }
        let (mut a, mut b) = (num.abs(), den);
        while b != 0 {
            (a, b) = (b, a % b);
        }
        let (num, den) = (num / a, den / a);
        if den > 1_000_000_000 {
            return Err(EditError::Time);
        }
        Ok(Self {
            num: i64::try_from(num).map_err(|_| EditError::Time)?,
            den: den as i64,
        })
    }

    pub fn checked_add(self, rhs: Self) -> Result<Self, EditError> {
        self.offset(rhs, 1)
    }

    pub fn checked_sub(self, rhs: Self) -> Result<Self, EditError> {
        self.offset(rhs, -1)
    }

    fn offset(self, rhs: Self, sign: i128) -> Result<Self, EditError> {
        Self::reduce(
            i128::from(self.num) * i128::from(rhs.den)
                + sign * i128::from(rhs.num) * i128::from(self.den),
            i128::from(self.den) * i128::from(rhs.den),
        )
    }
}

impl PartialOrd for Time {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for Time {
    fn cmp(&self, other: &Self) -> Ordering {
        (i128::from(self.num) * i128::from(other.den))
            .cmp(&(i128::from(other.num) * i128::from(self.den)))
    }
}

impl fmt::Display for Time {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.den == 1 {
            write!(f, "{}s", self.num)
        } else {
            write!(f, "{}/{}s", self.num, self.den)
        }
    }
}

impl FromStr for Time {
    type Err = EditError;

    fn from_str(input: &str) -> Result<Self, Self::Err> {
        let number = input.strip_suffix('s').ok_or(EditError::Time)?;
        let integer = |s: &str| s.parse::<i64>().map_err(|_| EditError::Time);
        if let Some((n, d)) = number.split_once('/') {
            Self::new(integer(n)?, integer(d)?)
        } else if let Some((whole, fraction)) = number.split_once('.') {
            if !(1..=9).contains(&fraction.len())
                || !fraction.bytes().all(|byte| byte.is_ascii_digit())
            {
                return Err(EditError::Time);
            }
            let den = 10_i64.pow(fraction.len() as u32);
            let part = integer(fraction)? * if whole.starts_with('-') { -1 } else { 1 };
            Self::reduce(
                i128::from(integer(whole)?) * i128::from(den) + i128::from(part),
                i128::from(den),
            )
        } else {
            Self::new(integer(number)?, 1)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fractional_broadcast_rate_and_negative_subsecond_timecode_are_exact() {
        assert_eq!(
            "3600s"
                .parse::<Time>()
                .unwrap()
                .checked_add("1001/24000s".parse().unwrap())
                .unwrap()
                .to_string(),
            "86401001/24000s",
        );
        assert_eq!("-0.125s".parse::<Time>().unwrap().to_string(), "-1/8s");
        for invalid in [
            "2/0s",
            "1/-2s",
            "0.1234567891s",
            "nan",
            "9223372036854775807s",
        ] {
            assert!(invalid.parse::<Time>().is_err());
        }
    }
}
