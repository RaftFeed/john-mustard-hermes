package meowcaller
import("testing";"go.mau.fi/whatsmeow/types")
func TestOutgoingPreparationPerDevice(t *testing.T){
 creator:=types.NewJID("100",types.HiddenUserServer);to:=types.NewJID("200",types.HiddenUserServer);to.Device=1
 e:=&engine{calls:map[string]*engineCall{"test":{direction:CallDirectionOutgoing,creator:creator,call:&Call{phase:CallPhaseCalling}}}}
 node:=e.prepareOutgoing("test",to);if node==nil{t.Fatal("preaccepted outgoing device received no preparation")};kids:=node.GetChildren();if len(kids)!=1||kids[0].Tag!="mute_v2"||kids[0].AttrGetter().String("mute-state")!="0"{t.Fatal("wrong outgoing preparation")}
 if e.prepareOutgoing("test",to)!=nil{t.Fatal("duplicate preparation")};to.Device=2;if e.prepareOutgoing("test",to)==nil{t.Fatal("second device skipped")};if e.prepareOutgoing("unknown",to)!=nil{t.Fatal("unknown call prepared")}
 e.calls["test"].direction=CallDirectionIncoming;to.Device=3;if e.prepareOutgoing("test",to)!=nil{t.Fatal("incoming call prepared")}
}
