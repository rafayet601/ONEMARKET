package prng

var FromState = fromState

func (r *Rand) State() [4]uint64 { return r.s }
