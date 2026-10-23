package meowcaller

import (
 "github.com/purpshell/meowcaller/signaling"
 waBinary "go.mau.fi/whatsmeow/binary"
 "go.mau.fi/whatsmeow/types"
)

// Prepare each outgoing recipient device once. This is a diagnostic handshake
// compatibility patch; its live result must be checked before treating it as a fix.
func(e *engine)prepareOutgoing(id string,to types.JID)*waBinary.Node{
 e.mu.Lock();defer e.mu.Unlock();m:=e.calls[id]
 if m==nil||m.direction!=CallDirectionOutgoing||m.call==nil||m.call.State()==CallPhaseEnded||to.IsEmpty(){return nil}
 if m.preparationSent==nil{m.preparationSent=map[string]bool{}}
 if m.preparationSent[to.String()]{return nil};m.preparationSent[to.String()]=true
 n:=signaling.BuildMuteV2(id,to,m.creator,"0");return &n
}
